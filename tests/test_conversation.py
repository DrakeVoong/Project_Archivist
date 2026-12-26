import uuid
import pytest

from archivist.core.conversation import Conversation
from archivist.core.exceptions import EmptyConversationError
from archivist.core.type import AssistantMessage, Content, UserMessage


def test_empty_conversation_raises():
    conv = Conversation()
    with pytest.raises(EmptyConversationError):
        conv.get_message_chain()


def test_append_and_branch():
    conv = Conversation()
    user_node = conv.append(UserMessage("User", Content("hi")))
    first_reply = conv.append(AssistantMessage("CLaRA", Content("hello v1")))
    second_reply = conv.branch(AssistantMessage("CLaRA", Content("hello v2")), parent=user_node)

    chain = conv.get_message_chain()
    assert [node.message.content.text for node in chain] == ["hi", "hello v2"]
    assert user_node.children == [first_reply, second_reply]


def test_get_msg_from_uuid():
    conv = Conversation()
    msg = UserMessage("User", Content("hello"))
    node = conv.append(msg)

    assert conv.get_msg_from_uuid(msg.id) is node
    assert conv.get_msg_from_uuid(uuid.uuid4()) is None


def test_from_dict():
    conv_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    assistant_id = str(uuid.uuid4())

    data = {
        "uuid": conv_id,
        "title": "Test Chat",
        "time_ns": 1000,
        "messages": [
            {
                "uuid": user_id,
                "parent_uuid": None,
                "role": "user",
                "name": "User",
                "time_ns": 100,
                "content": [{"text": "hello"}],
            },
            {
                "uuid": assistant_id,
                "parent_uuid": user_id,
                "role": "assistant",
                "name": "CLaRA",
                "time_ns": 200,
                "content": [{"text": "hi there"}],
                "reasoning": None,
                "model": "local",
                "finish_reason": "stop",
                "tool_calls": [],
            },
        ],
        "active_node_uuid": assistant_id
    }

    conv = Conversation.from_dict(data)
    chain = conv.get_message_chain()

    assert conv.conv_uuid == uuid.UUID(conv_id)
    assert conv.title == "Test Chat"
    assert [node.message.content.text for node in chain] == ["hello", "hi there"]
