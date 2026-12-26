import sqlite3
import uuid

import pytest

import archivist.storage.SQLite as sqlite_mod
from archivist.core.conversation import Conversation
from archivist.core.type import (
    AssistantMessage,
    Content,
    MessageNode,
    ToolCall,
    ToolMessage,
    UserMessage,
)


def test_init_creates_tables(monkeypatch, tmp_path):
    monkeypatch.setattr(sqlite_mod, "CONV_PATH", tmp_path)
    db = sqlite_mod.SQLDB()

    version = db.conn.execute("PRAGMA user_version").fetchone()[0]
    assert version == 4
    db.close()


def test_schema_version_mismatch(monkeypatch, tmp_path):
    conn = sqlite3.connect(tmp_path / "conversations.db")
    conn.execute("PRAGMA user_version = 99")
    conn.close()

    monkeypatch.setattr(sqlite_mod, "CONV_PATH", tmp_path)
    with pytest.raises(RuntimeError):
        sqlite_mod.SQLDB()


def test_insert_and_load_conversation(monkeypatch, tmp_path):
    monkeypatch.setattr(sqlite_mod, "CONV_PATH", tmp_path)
    db = sqlite_mod.SQLDB()

    conv = Conversation()
    conv.title = "Saved Chat"
    u1 = conv.append(UserMessage("User", Content("list files")))
    a1 = conv.append(
        AssistantMessage(
            "CLaRA",
            Content(""),
            model="local",
            finish_reason="tool_calls",
            tool_calls=(ToolCall("call_1", "ls", '{"relative_path": "."}'),),
        )
    )
    t1 = conv.append(ToolMessage("ls", Content("['README.md']"), tool_call_id="call_1", success=True))
    conv.branch(AssistantMessage("CLaRA", Content("alt reply"), model="local", finish_reason="stop"), parent=u1)

    db.insert_conversation(conv)
    loaded = db.load_conversation(conv.conv_uuid)
    db.close()

    assert loaded.title == "Saved Chat"
    assert len(loaded.uuid_index) == 4
    assert loaded.get_msg_from_uuid(a1.message.id).message.tool_calls[0].name == "ls"
    assert loaded.get_msg_from_uuid(t1.message.id).message.success is True


def test_insert_orphan_node_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(sqlite_mod, "CONV_PATH", tmp_path)
    db = sqlite_mod.SQLDB()

    conv = Conversation()
    missing_parent = MessageNode(UserMessage("User", Content("missing")))
    orphan = MessageNode(AssistantMessage("CLaRA", Content("orphan")), parent=missing_parent)

    with pytest.raises(sqlite3.IntegrityError):
        db.insert_message_node(orphan, conv)
    db.close()


def test_missing_conversation_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(sqlite_mod, "CONV_PATH", tmp_path)
    db = sqlite_mod.SQLDB()

    with pytest.raises(ValueError):
        db.get_conversation(uuid.uuid4())
    db.close()


def test_insert_standalone_message(monkeypatch, tmp_path):
    monkeypatch.setattr(sqlite_mod, "CONV_PATH", tmp_path)
    db = sqlite_mod.SQLDB()

    summary = AssistantMessage("CLaRA", Content("Conversation summary"), model="local", finish_reason="stop")
    db.insert_message(summary, sqlite_mod.Source.SUMMARY)

    msg_row = db.conn.execute("SELECT source, role FROM message WHERE uuid = ?", (str(summary.id),)).fetchone()
    link_row = db.conn.execute("SELECT 1 FROM conversation_message WHERE message_uuid = ?", (str(summary.id),)).fetchone()
    db.close()

    assert msg_row["source"] == sqlite_mod.Source.SUMMARY
    assert msg_row["role"] == "assistant"
    assert link_row is None


def test_active_node_persisted_across_branches(monkeypatch, tmp_path):
    monkeypatch.setattr(sqlite_mod, "CONV_PATH", tmp_path)
    db = sqlite_mod.SQLDB()

    conv = Conversation()
    u1 = conv.append(UserMessage("User", Content("hi")))
    a1 = conv.append(AssistantMessage("CLaRA", Content("first reply"), model="local", finish_reason="stop"))
    conv.branch(AssistantMessage("CLaRA", Content("second reply"), model="local", finish_reason="stop"), parent=u1)
    conv.active_node = a1

    db.insert_conversation(conv)
    loaded = db.load_conversation(conv.conv_uuid)
    db.close()

    assert loaded.active_node is not None
    assert loaded.active_node.message.id == a1.message.id


def test_insert_message_node_updates_active_node(monkeypatch, tmp_path):
    monkeypatch.setattr(sqlite_mod, "CONV_PATH", tmp_path)
    db = sqlite_mod.SQLDB()

    conv = Conversation()
    u1 = conv.append(UserMessage("User", Content("hi")))
    db.insert_message_node(u1, conv)

    a1 = conv.append(AssistantMessage("CLaRA", Content("hello"), model="local", finish_reason="stop"))
    db.insert_message_node(a1, conv)

    loaded = db.load_conversation(conv.conv_uuid)
    db.close()

    assert len(loaded.uuid_index) == 2
    assert loaded.active_node is not None
    assert loaded.active_node.message.id == a1.message.id
