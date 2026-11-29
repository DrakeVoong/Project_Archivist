import time
from openai.types.chat import ChatCompletionMessageParam
import json
import argparse
from pathlib import Path
from collections.abc import Iterator
import logging

log = logging.getLogger("archivist.core.harness" if __name__ == "__main__" else __name__)

from archivist.core.agent import Agent
from archivist.core.conversation import Conversation
from archivist.core.exceptions import TimeoutError
from archivist.core.type import Message, Content, UserMessage, AssistantMessage, SystemMessage, ToolMessage, ToolCall
from archivist.llm_providers.provider import Provider
from archivist.llm_providers.llamacpp_server import LlamaCPPServer
from archivist.llm_providers.serialize import convert_to_openai
from archivist.storage.SQLite import SQLDB
from archivist.core.tool import call_tool, get_tools
from archivist.config.settings import CONV_PATH, LOG_PATH
from archivist.core.logger import setup_logging


# llama-server can take a while loading a model on local hardware
TIMEOUT = 30
class Harness:
    def __init__(self):
        log.info("Harness started")
        self.db = SQLDB()
        self.agent = Agent("CLaRA") # primary agent
        self.conversation = Conversation()
        self.provider = self._start_provider()

    def _start_provider(self) -> LlamaCPPServer:
        llama_cpp = LlamaCPPServer("5002")
        llama_cpp.connect_model("Qwen3.6-35B-A3B-UD-Q4_K_M.gguf")

        start = time.time()
        while llama_cpp.get_status() != 200:
            time.sleep(1)
            if time.time() - start >= TIMEOUT:
                log.error("llama-server did not start in %s seconds.", TIMEOUT)
                raise TimeoutError(f"llama.cpp server did not start in {TIMEOUT} seconds.")

        return llama_cpp

    def build_context(self) -> list[ChatCompletionMessageParam]:
        """
        The system prompt/context is rebuilt every conversation so switching models is simple
        """
        message_nodes = self.conversation.get_message_chain()

        system_content = Content(self.agent.system_instruct)
        system_message = SystemMessage("system", system_content)
        system_message = convert_to_openai(system_message)

        messages = [system_message]
        for message_node in message_nodes:
            messages.append(convert_to_openai(message_node.message))

        return messages

    def add_and_save(self, message:Message):
        node = self.conversation.append(message)
        self.db.insert_message_node(node, self.conversation)
        return node

    def send_message(self, text: str, user_name: str = "User") -> Iterator[Message]:
        user_msg = UserMessage(user_name, Content(text))
        log.info("Received user message: %s", user_msg.id)
        self.add_and_save(user_msg)
        yield from self._run_turn()

    def _run_turn(self) -> Iterator[Message]:
        log_tool_names = []
        while True:
            context = self.build_context()
            response = self.provider.generate_openai(context, self.agent.sampling, get_tools())
            assistant_response = response.choices[0].message.content

            if assistant_response is None:
                assistant_response = ""

            tool_calls:list[ToolCall] = []
            log_tool_names = []
            if response.choices[0].finish_reason == "tool_calls":
                raw_tool_calls = response.choices[0].message.tool_calls
                if not raw_tool_calls:
                    raise ValueError("Expected tool calls but got none.")
                for tool_call in raw_tool_calls:
                    if tool_call.type != "function":
                        raise ValueError("Unsupported custom tool call.")
                    tool_calls.append(ToolCall(tool_call.id, tool_call.function.name, tool_call.function.arguments))
                    log_tool_names.append(f"{tool_call.function.name}")


            # build AssistantMessage from response (with tool_calls if any)
            assistant_content = Content(assistant_response)
            assistant_message = AssistantMessage(self.agent.name, 
                                            assistant_content, 
                                            getattr(response.choices[0].message, "reasoning_content", None), 
                                            response.model, 
                                            response.choices[0].finish_reason, 
                                            tuple(tool_calls)
                                            )
            self.add_and_save(assistant_message)
            yield assistant_message  # interface receives tool-call intent OR final reply here

            if response.choices[0].finish_reason != "tool_calls":
                log.info("Received assistant message: %s", assistant_message.id)
                break

            log.info("Received tool call(s): %s", ", ".join(log_tool_names))
            for tool_call in tool_calls:
                args = json.loads(tool_call.arguments)
                tool_content = Content(call_tool(tool_call.name, args))
                tool_message = ToolMessage(tool_call.name, tool_content, tool_call.id)
                self.add_and_save(tool_message)