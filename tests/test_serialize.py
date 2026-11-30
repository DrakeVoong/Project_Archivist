import uuid
import pytest

from archivist.core.type import (
    AssistantMessage,
    Content,
    SamplingConfig,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
    message_from_row,
)
from archivist.llm_providers.serialize import convert_to_openai


def test_convert_basic_messages():
    sys_msg = SystemMessage("system", Content("rules"))
    user_msg = UserMessage("User", Content("hi"))
    tool_msg = ToolMessage("ls", Content("[]"), tool_call_id="call_1")

    assert convert_to_openai(sys_msg) == {"role": "system", "content": "rules"}
    assert convert_to_openai(user_msg) == {"role": "user", "content": "hi"}
    assert convert_to_openai(tool_msg) == {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": "[]",
    }


def test_convert_assistant_message():
    plain = AssistantMessage("CLaRA", Content("hello"))
    assert convert_to_openai(plain) == {"role": "assistant", "content": "hello"}

    with_tools = AssistantMessage(
        "CLaRA",
        Content(""),
        reasoning="checking files",
        tool_calls=(ToolCall("tc_1", "ls", '{"relative_path": "."}'),),
    )
    converted = convert_to_openai(with_tools)

    assert converted["reasoning_content"] == "checking files"
    assert converted["tool_calls"][0]["function"]["name"] == "ls"


def test_convert_invalid_type_raises():
    with pytest.raises(TypeError):
        convert_to_openai("not a message")  # type: ignore[arg-type]


def test_message_from_row():
    msg_id = str(uuid.uuid4())
    msg = message_from_row(
        {
            "uuid": msg_id,
            "role": "user",
            "name": None,
            "time_ns": 42,
            "content": [],
        }
    )

    assert isinstance(msg, UserMessage)
    assert msg.content.text == ""
    assert msg.id == uuid.UUID(msg_id)


def test_sampling_config_kwargs():
    cfg = SamplingConfig(
        temperature=0.6,
        top_p=0.95,
        top_k=20,
        min_p=0.05,
        presence_penalty=0.0,
        repetition_penalty=1.1,
    )
    assert cfg.get_openai_llamacpp_kwargs() == {
        "top_k": 20,
        "min_p": 0.05,
        "repetition_penalty": 1.1,
    }
