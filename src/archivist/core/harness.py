import json
import logging
import time
import uuid
from collections.abc import Iterator

from openai.types.chat import ChatCompletionMessageParam

log = logging.getLogger(__name__)

from archivist.core.agent import Agent
from archivist.core.conversation import Conversation
from archivist.core.exceptions import TimeoutError
from archivist.core.tool import call_tool, get_tools
from archivist.core.type import (
    AssistantMessage,
    Content,
    Message,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)
from archivist.llm_providers.llamacpp_server import LlamaCPPServer
from archivist.llm_providers.serialize import convert_to_openai
from archivist.storage.SQLite import SQLDB

# llama-server can take a while loading a model on local hardware
TIMEOUT = 30
TITLE_WORD_LIMIT = 4
REPEAT_TOOL_LIMIT = 3

class Harness:
    def __init__(self):
        log.info("Harness started")
        self.db = SQLDB()
        self.agent = Agent("CLaRA") # primary agent
        self.conversation = Conversation()
        self.provider = self._start_provider()
        self.tool_hashes = []

    def _start_provider(self) -> LlamaCPPServer:
        llama_cpp = LlamaCPPServer("5002")
        llama_cpp.connect_model("Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf")

        start = time.time()
        while llama_cpp.get_status() != 200:
            time.sleep(1)
            if time.time() - start >= TIMEOUT:
                log.error("llama-server did not start in %s seconds.", TIMEOUT)
                raise TimeoutError(f"llama.cpp server did not start in {TIMEOUT} seconds.")

        return llama_cpp

    def build_context(self, agent:Agent) -> list[ChatCompletionMessageParam]:
        """
        The system prompt/context is rebuilt every conversation so switching models is simple
        """
        message_nodes = self.conversation.get_message_chain()

        system_content = Content(agent.system_instruct)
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

    def send_message(self, text: str, user_name: str = "User") -> Iterator[dict]:
        user_msg = UserMessage(user_name, Content(text))
        log.info("Received user message: %s", user_msg.id)
        self.add_and_save(user_msg)
        yield from self._run_turn()

    def _run_turn(self) -> Iterator[dict]:
        while True:
            context = self.build_context(self.agent)

            text_content = []
            reasoning_content = []
            tool_call_buffers: dict[int, dict[str, str]] = {}
            finish_reason = ""
            model = ""

            # Parse streaming tokens
            for chunk in self.provider.generate_openai_stream(context, self.agent.sampling, get_tools()):
                model = chunk.model or model
                if not chunk.choices:
                    continue

                choice = chunk.choices[0]
                if choice.finish_reason:
                    finish_reason = choice.finish_reason

                delta = choice.delta

                # Reasoning
                reasoning_delta = getattr(delta, "reasoning_content", None)
                if reasoning_delta:
                    reasoning_content.append(reasoning_delta)
                    yield {"type":"reasoning", "content":reasoning_delta}

                # Final Response
                if delta.content:
                    text_content.append(delta.content)
                    yield  {"type":"response", "content":delta.content}

                # Tool calls
                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        if tc.type is not None and tc.type != "function":
                            raise ValueError("Unsupported custom tool call.")

                        if tc.index not in tool_call_buffers:
                            tool_call_buffers[tc.index] = {"id": "", "name": "", "arguments": []}

                        buf = tool_call_buffers[tc.index]
                        if tc.id:
                            buf["id"] = tc.id
                        if tc.function:
                            if tc.function.name:
                                buf["name"] = tc.function.name
                            if tc.function.arguments:
                                buf["arguments"].append(tc.function.arguments)
                                content = {"token":tc.function.arguments, "index":tc.index, "id":tc.id}
                                yield {"type":"tool_call", "content":content}

            # Create the tool call object
            # This is to track what the assistant tool calls were in a message
            tool_calls: list[ToolCall] = []
            log_tool_names: list[str] = []
            for idx in sorted(tool_call_buffers):
                buf = tool_call_buffers[idx]
                tool_calls.append(ToolCall(buf["id"], buf["name"], "".join(buf["arguments"])))
                log_tool_names.append(buf["name"])

            if finish_reason == "tool_calls" and not tool_calls:
                raise ValueError("Expected tool calls but got none.")

            # build AssistantMessage from response (with tool_calls if any)
            assistant_content = Content("".join(text_content))
            assistant_message = AssistantMessage(self.agent.name, 
                                            assistant_content, 
                                            "".join(reasoning_content), 
                                            model, 
                                            finish_reason,
                                            tuple(tool_calls)
                                            )
            self.add_and_save(assistant_message)


            if finish_reason != "tool_calls":
                log.info("Received assistant message: %s", assistant_message.id)
                if self.conversation.title == "":
                    yield {"type":"title", "content":self.generate_title()}
                break

            # Call the functions/tools and append to conversation
            log.info("Received tool call(s): %s", ", ".join(log_tool_names))
            for tool_call in tool_calls:
                args = json.loads(tool_call.arguments)

                # Tool loop detection
                tool_hash = {"name":tool_call.name, "args":args}
                self.tool_hashes.append(tool_hash)
                count = self.tool_hashes.count(tool_hash)
                if count > REPEAT_TOOL_LIMIT:
                    log.warning("Repeated Tool call hash: %s called %d times with identical arguments.", tool_call.name, count)

                # Tool Error detection
                tool_result = call_tool(tool_call.name, args)
                success = True
                if tool_result.startswith("Error: "):
                    success = False

                tool_content = Content(tool_result)
                tool_message = ToolMessage(tool_call.name, tool_content, tool_call.id, success)
                self.add_and_save(tool_message)
                yield {"type":"tool_result", "content":{"name":tool_call.name, "result":tool_result}}

    def get_conversations(self) -> dict[uuid.UUID,str]:
        conversations = self.db.list_conversation()
        log.info("Received %s conversations from db.", len(conversations))
        return conversations

    def generate_title(self) -> str:
        title_prompt = UserMessage("user", Content("Generate a title for this conversation."))
        title_param = convert_to_openai(title_prompt)

        title_generator = Agent("title")
        context = self.build_context(title_generator)
        context.append(title_param)
        response = self.provider.generate_openai(context, title_generator.sampling)

        title_content = (response.choices[0].message.content or "").strip()
        if not title_content:
            log.error("Title generator did not return a message content.")
            raise ValueError()

        if title_content.count(" ") > TITLE_WORD_LIMIT - 1:
            log.error("Generated title too long")

        self.conversation.title = title_content
        self.db.update_conversation_title(self.conversation.conv_uuid, title_content)
        log.info("Generated title: %s", title_content)
        return title_content

    def load_conversation(self, uuid:uuid.UUID):
        self.conversation = self.db.load_conversation(uuid)

        for i, (msg_uuid, msg_node) in enumerate(self.conversation.uuid_index.items()):
            yield {"index":i, "msg_uuid":msg_uuid, "msg_node":msg_node}
