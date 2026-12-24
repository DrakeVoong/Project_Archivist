import json
import logging
import os
import signal
import subprocess
from typing import Generator, Iterable

import requests
from openai import OpenAI, omit
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionMessageParam,
    ChatCompletionToolUnionParam,
)

log = logging.getLogger(__name__)

from archivist.config.settings import DATA_PATH, LOG_PATH, settings
from archivist.core.type import SamplingConfig
from archivist.llm_providers.provider import Provider


class LlamaCPPServer(Provider):
    def __init__(self, port: str):
        self.llama_server_path = settings.LLAMA_CPP_DIR / "llama-server"
        self.port = port
        self.running = False
        self.log_file = LOG_PATH / "llama_server_log.txt"
        self.API_URL = f"http://127.0.0.1:{self.port}/v1/chat/completions"
        self.client = OpenAI(base_url=f"http://127.0.0.1:{self.port}/v1", api_key="none")
        self.model = "local"

    def _get_config(self):
        config_path = DATA_PATH / "llama_server_config.json"

        if not config_path.exists():
            raise FileNotFoundError(f"File {config_path} not found.")

        with open(config_path) as f:
            config = json.load(f)

        args = []
        for flag, value in config.items():
            if isinstance(value, bool):
                if value:
                    args.append(flag)
            else:
                args.extend([flag, str(value)])

        log.debug("Loaded llama-server config from %s",config_path)
        return args


    def connect(self, config: list):
        """
        Start llama-server in router mode
        """

        command = [self.llama_server_path, "--models-dir", settings.LLMS_DIR, *config]
        # Start llama-server
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
        with open(self.log_file, 'w') as f:
            self.process = subprocess.Popen(
                command,
                stdout=f,
                stderr=subprocess.STDOUT,
                text=True,
                creationflags=creationflags,
            )
            self.running = True

        return 1

    def connect_model(self, model:str):
        """
        Start llama-server in direct model loading mode
        """

        command = [self.llama_server_path, 
                   "-m", settings.LLMS_DIR / model, 
                   "--port", self.port, 
                   *self._get_config()
                   ]

        log.info("Starting llama-server on port %s (model=%s)", self.port, model)
        log.debug("llama-server command: %s", command)
        # Execute the llama-server command as a seperate process
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
        with open(self.log_file, 'w') as f:
            self.process = subprocess.Popen(
                command,
                stdout=f,
                stderr=subprocess.STDOUT,
                text=True,
                creationflags=creationflags,
                env={**os.environ, "LLAMA_MOE_CACHE_TRACE": str(LOG_PATH / "moe_trace.bin")},
            )
            self.running = True

        return 1

    def get_available_models(self):
        """
        Not Implemented yet
        """
        if not self.running:
            return -1
        
    def generate(self, messages:list[dict[str,str]]):
        """
        Generate an LLM response using requests module
        """
        data = {
            "messages": messages,
            "stream": False,
            "temperature": 0.9,
            "top_p": 0.9,
            "top_k": 40,
            "min_p": 0,
        }

        response = requests.post(self.API_URL, json=data)
        response.raise_for_status()
        return response.json()

    def generate_openai(self, messages: Iterable[ChatCompletionMessageParam], sampling_config:SamplingConfig, 
                        tools: Iterable[ChatCompletionToolUnionParam] | None = None) -> ChatCompletion:
        log.info("Generating response")
        response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=tools if tools else omit,
                # Sampling
                temperature=sampling_config.temperature,
                top_p=sampling_config.top_p,
                presence_penalty=sampling_config.presence_penalty,
                extra_body=sampling_config.get_openai_llamacpp_kwargs()
                )
        timings = getattr(response, "timings", None)
        if timings is not None:
            log.info("Response generated (tok/s=%.2f, cached=%s, prompt=%s, predicted=%s)",
                     timings["predicted_per_second"], timings["cache_n"], timings["prompt_n"], timings["predicted_n"])
        return response

    def generate_stream(self, messages:str) -> Generator:
        payload = {"messages": messages, "stream": True}
        with requests.post(self.API_URL, json=payload, stream=True) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line:
                    continue
                line = line.decode("utf-8")
                if line.startswith("data: "):
                    data = line[len("data: "):]
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    yield chunk

    def generate_openai_stream(self, messages: Iterable[ChatCompletionMessageParam], sampling_config:SamplingConfig, 
                        tools: Iterable[ChatCompletionToolUnionParam] | None = None):
        log.info("Streaming response")
        with self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=tools if tools else omit,
                # Sampling
                temperature=sampling_config.temperature,
                top_p=sampling_config.top_p,
                presence_penalty=sampling_config.presence_penalty,
                extra_body=sampling_config.get_openai_llamacpp_kwargs(),
                stream=True
                ) as stream:
            for chunk in stream:
                timings = getattr(chunk, "timings", None)
                if timings is not None:
                    log.info(
                        "Response generated (tok/s=%.2f, cached=%s, prompt=%s, predicted=%s)",
                        timings["predicted_per_second"],
                        timings["cache_n"],
                        timings["prompt_n"],
                        timings["predicted_n"],
                    )      
                yield chunk

    def get_status(self):
        if self.port == -1:
            log.warning("llama-server is not running")
            return 404

        try:
            response = requests.get(f"http://127.0.0.1:{self.port}/health", stream=False)
        except requests.exceptions.ConnectionError as e:
            log.error("Error connecting to llama-server: %s", e)
            return 404

        if response.status_code == 503:
            return 503
        else:
            return 200

    def disconnect(self):
        """
        Stop llama-server
        """

        if self.running and self.process:
            if self.process.poll() is None:
                # Send CTRL_BREAK_EVENT on Windows so llama-server exits cleanly and flushes stats/trace
                if os.name == "nt":
                    self.process.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.terminate()
                    self.process.wait()
            self.running = False
            log.info("Stopped llama-server on port %s", self.port)

    def __del__(self):
        self.disconnect()