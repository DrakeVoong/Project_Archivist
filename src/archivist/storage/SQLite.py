import json
import logging
import sqlite3
import uuid
from dataclasses import asdict
from enum import IntEnum

from archivist.config.settings import CONV_PATH
from archivist.core.conversation import Conversation
from archivist.core.type import AssistantMessage, Message, MessageNode, ToolMessage

log = logging.getLogger(__name__)

# Ai once again :c


class Source(IntEnum):
    CONVERSATION = 1
    SUMMARY = 2
    MEMORY = 3


class SQLDB:
    """SQLite storage for messages and conversations."""

    def __init__(self):
        self.conn: sqlite3.Connection = self._connect()
        self._create_tables()

    def _connect(self) -> sqlite3.Connection:
        log.info("Connecting to SQLite")
        conn = sqlite3.connect(CONV_PATH / "conversations.db")
        conn.row_factory = sqlite3.Row
        # foreign_keys is per-connection and must be enabled on every open.
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def _create_tables(self):
        SCHEMA_VERSION = 4

        # One row per conversation.
        CONVERSATION = """CREATE TABLE IF NOT EXISTS conversation (
            uuid    TEXT NOT NULL PRIMARY KEY,
            title   TEXT,
            active_node_uuid TEXT REFERENCES conversation_message(message_uuid) ON DELETE SET NULL,
            time_ns INTEGER NOT NULL
        ) STRICT;"""

        # Base table shared by all message kinds (conversation, summary, memory, etc.).
        MESSAGE = """CREATE TABLE IF NOT EXISTS message (
            uuid    TEXT NOT NULL PRIMARY KEY,
            source  INTEGER NOT NULL,
            role    TEXT NOT NULL CHECK (role IN ('system','user','assistant','tool')),
            name    TEXT,
            time_ns INTEGER NOT NULL
        ) STRICT;"""

        # Links conversation messages to a conversation and tracks branch tree via parent_uuid.
        CONVERSATION_MESSAGE = """CREATE TABLE IF NOT EXISTS conversation_message (
            message_uuid TEXT NOT NULL PRIMARY KEY REFERENCES message(uuid) ON DELETE CASCADE,
            conv_uuid    TEXT NOT NULL REFERENCES conversation(uuid) ON DELETE CASCADE,
            parent_uuid  TEXT REFERENCES conversation_message(message_uuid) ON DELETE CASCADE
        ) STRICT;"""

        # Ordered parts of a message: text, or a file path for imgs, videos, etc.
        CONTENT = """CREATE TABLE IF NOT EXISTS content (
            id           INTEGER PRIMARY KEY,
            message_uuid TEXT NOT NULL REFERENCES message(uuid) ON DELETE CASCADE,
            position     INTEGER NOT NULL DEFAULT 0,
            type         TEXT NOT NULL,
            text         TEXT,
            path         TEXT,
            UNIQUE (message_uuid, position),
            CHECK (text IS NOT NULL OR path IS NOT NULL)
        ) STRICT;"""

        # Assistant-only metadata (1:1 with message).
        ASSISTANT = """CREATE TABLE IF NOT EXISTS assistant_message (
            message_uuid  TEXT NOT NULL PRIMARY KEY REFERENCES message(uuid) ON DELETE CASCADE,
            reasoning     TEXT,
            model         TEXT NOT NULL,
            finish_reason TEXT,
            tool_calls    TEXT
        ) STRICT;"""

        # Tool-only metadata (1:1 with message).
        TOOL = """CREATE TABLE IF NOT EXISTS tool_message (
            message_uuid TEXT NOT NULL PRIMARY KEY REFERENCES message(uuid) ON DELETE CASCADE,
            tool_call_id TEXT NOT NULL,
            success      INTEGER NOT NULL DEFAULT 0,
            retry        INTEGER NOT NULL DEFAULT 0
        ) STRICT;"""

        # content(message_uuid) is already covered by UNIQUE(message_uuid, position).
        INDEXES = """CREATE INDEX IF NOT EXISTS idx_conv_msg_conv   ON conversation_message(conv_uuid);
        CREATE INDEX IF NOT EXISTS idx_conv_msg_parent ON conversation_message(parent_uuid);
        CREATE INDEX IF NOT EXISTS idx_message_source  ON message(source);
        """

        SCHEMA = "\n".join([
            CONVERSATION,
            MESSAGE,
            CONVERSATION_MESSAGE,
            CONTENT,
            ASSISTANT,
            TOOL,
            INDEXES,
        ])

        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            with self.conn:
                self.conn.executescript(SCHEMA)
                self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            log.info("Initialized SQLite schema v%s", SCHEMA_VERSION)
        elif version != SCHEMA_VERSION:
            raise RuntimeError(f"DB schema v{version}, code expects v{SCHEMA_VERSION}")

    def _ensure_conversation(self, conv: Conversation):
        """Insert the conversation row if missing; leaves existing title untouched."""
        self.conn.execute(
            "INSERT OR IGNORE INTO conversation (uuid, title, active_node_uuid, time_ns) VALUES (?, ?, ?, ?)",
            (str(conv.conv_uuid), conv.title, None, conv.time_ns),
        )

    def _insert_message_rows(self, msg: Message, source: Source):
        """Insert base message, content, and subtype rows within an active transaction."""
        msg_uuid = str(msg.id)
        self.conn.execute(
            """INSERT INTO message (uuid, source, role, name, time_ns)
            VALUES (?, ?, ?, ?, ?)""",
            (msg_uuid, int(source), msg.role, msg.name or None, msg.time_ns),
        )
        self.conn.execute(
            """INSERT INTO content (message_uuid, position, type, text)
            VALUES (?, ?, ?, ?)""",
            (msg_uuid, 0, "text", msg.content.text),
        )

        if isinstance(msg, AssistantMessage):
            tool_calls = json.dumps([asdict(tc) for tc in msg.tool_calls]) if msg.tool_calls else None
            self.conn.execute(
                """INSERT INTO assistant_message (message_uuid, reasoning, model, finish_reason, tool_calls)
                VALUES (?, ?, ?, ?, ?)""",
                (msg_uuid, msg.reasoning, msg.model, msg.finish_reason, tool_calls),
            )
        elif isinstance(msg, ToolMessage):
            self.conn.execute(
                """INSERT INTO tool_message (message_uuid, tool_call_id, success, retry)
                VALUES (?, ?, ?, ?)""",
                (msg_uuid, msg.tool_call_id, msg.success, msg.retry),
            )

    def _insert_conversation_node(self, node: MessageNode, conv_uuid: uuid.UUID):
        """Insert a message and link it into a conversation tree."""
        self._insert_message_rows(node.message, Source.CONVERSATION)
        parent_uuid = None if node.parent_id is None else str(node.parent_id)
        self.conn.execute(
            """INSERT INTO conversation_message (message_uuid, conv_uuid, parent_uuid)
            VALUES (?, ?, ?)""",
            (str(node.message.id), str(conv_uuid), parent_uuid),
        )

    def _update_conversation_active_node(self, conv_uuid: uuid.UUID, active_node: MessageNode | None):
        active_id = None if active_node is None else str(active_node.message.id)
        self.conn.execute(
            "UPDATE conversation SET active_node_uuid = ? WHERE uuid = ?",
            (active_id, str(conv_uuid)),
        )

    def update_conversation_title(self, conv_uuid:uuid.UUID, title:str):
        with self.conn:
            self.conn.execute(
                "UPDATE conversation SET title = ? WHERE uuid = ?",
                (title, str(conv_uuid)),
            )

    def insert_message(self, msg: Message, source: Source):
        """Persist a standalone message outside of any conversation."""
        with self.conn:
            self._insert_message_rows(msg, source)
        log.debug("Inserted standalone message %s (source=%s)", msg.id, source.name)

    def insert_message_node(self, node: MessageNode, conv: Conversation):
        """Persist a conversation message, creating the conversation row if needed."""
        with self.conn:
            self._ensure_conversation(conv)
            self._insert_conversation_node(node, conv.conv_uuid)
            self._update_conversation_active_node(conv.conv_uuid, conv.active_node)
        log.debug("Inserted message node %s into conversation %s", node.message.id, conv.conv_uuid)

    def insert_conversation(self, conv: Conversation):
        """Persist an entire in-memory conversation in one transaction."""
        with self.conn:
            self.conn.execute(
                "INSERT INTO conversation (uuid, title, active_node_uuid, time_ns) VALUES (?, ?, ?, ?)",
                (str(conv.conv_uuid), conv.title, None, conv.time_ns),
            )
            # Relies on uuid_index insertion order so parents exist before children.
            for node in conv.uuid_index.values():
                self._insert_conversation_node(node, conv.conv_uuid)
            self._update_conversation_active_node(conv.conv_uuid, conv.active_node)


    def get_conversation(self, conv_uuid: uuid.UUID) -> dict:
        """Load every message in a conversation (all branches), oldest first."""
        conv_key = str(conv_uuid)
        conv_row = self.conn.execute(
            "SELECT uuid, title, active_node_uuid, time_ns FROM conversation WHERE uuid = ?",
            (conv_key,),
        ).fetchone()
        if conv_row is None:
            raise ValueError(f"conversation {conv_uuid} not in DB")

        messages = [
            dict(r)
            for r in self.conn.execute(
                """SELECT m.*, cm.conv_uuid, cm.parent_uuid,
                          a.reasoning, a.model, a.finish_reason, a.tool_calls,
                          t.tool_call_id, t.success, t.retry
                FROM conversation_message cm
                JOIN message m ON m.uuid = cm.message_uuid
                LEFT JOIN assistant_message a ON a.message_uuid = m.uuid
                LEFT JOIN tool_message t ON t.message_uuid = m.uuid
                WHERE cm.conv_uuid = ?
                ORDER BY m.time_ns, m.rowid""",
                (conv_key,),
            )
        ]

        by_uuid = {m["uuid"]: m for m in messages}
        for m in messages:
            m["content"] = []
            if m["role"] == "assistant":
                m["tool_calls"] = json.loads(m["tool_calls"]) if m["tool_calls"] else []
            elif m["role"] == "tool":
                m["success"] = bool(m["success"])

        for c in self.conn.execute(
            """SELECT c.* FROM content c
            JOIN conversation_message cm ON cm.message_uuid = c.message_uuid
            WHERE cm.conv_uuid = ?
            ORDER BY c.message_uuid, c.position""",
            (conv_key,),
        ):
            by_uuid[c["message_uuid"]]["content"].append(dict(c))

        return {
            "uuid": conv_key,
            "time_ns": conv_row["time_ns"],
            "title": conv_row["title"],
            "active_node_uuid": conv_row["active_node_uuid"],
            "messages": messages,
        }

    def list_conversation(self) -> dict[uuid.UUID, str]:
        rows = self.conn.execute(
            "SELECT uuid, title FROM conversation ORDER BY time_ns DESC, rowid DESC"
        )
        return {uuid.UUID(r["uuid"]): r["title"] or "" for r in rows}


    def load_conversation(self, conv_uuid: uuid.UUID) -> Conversation:
        return Conversation.from_dict(self.get_conversation(conv_uuid))

    def close(self):
        conn = getattr(self, "conn", None)
        if conn is not None:
            conn.close()
            self.conn = None
            log.info("Closed SQLite connection")

    def __del__(self):
        self.close()
