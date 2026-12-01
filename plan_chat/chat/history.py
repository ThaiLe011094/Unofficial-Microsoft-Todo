import json
from dataclasses import dataclass
from datetime import UTC, datetime

from plan_chat.actions.models import ActionType, ProposedAction
from plan_chat.chat.rewind import UndoRecord
from plan_chat.storage.db import LockedConnection


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class ChatMessage:
    id: int
    role: str
    content: str


@dataclass
class PendingDeletes:
    """Deletions an AI reply proposed, waiting for the user's OK."""

    reply_id: int
    turn_id: int
    actions: list[ProposedAction]
    descriptions: list[str]  # what each would delete, e.g. "'Plan trip' (Work)"


class ChatHistoryStore:
    def __init__(self, conn: LockedConnection):
        self.conn = conn

    def append(self, role: str, content: str) -> int:
        with self.conn.lock:
            cursor = self.conn.execute(
                "INSERT INTO chat_messages (role, content, created_at) VALUES (?, ?, ?)", (role, content, _now())
            )
            self.conn.commit()
            return cursor.lastrowid

    def recent(self, limit: int = 20) -> list[dict]:
        """The last messages in the shape sent to the model (role and content only)."""
        return [{"role": m.role, "content": m.content} for m in self.messages(limit)]

    def messages(self, limit: int = 50) -> list[ChatMessage]:
        with self.conn.lock:
            rows = self.conn.execute(
                "SELECT id, role, content FROM chat_messages ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [ChatMessage(r["id"], r["role"], r["content"]) for r in reversed(rows)]

    def log_actions(self, message_id: int, records: list[UndoRecord]) -> None:
        if not records:
            return
        with self.conn.lock:
            self.conn.executemany(
                "INSERT INTO chat_action_log (message_id, description, undo_json, created_at) VALUES (?, ?, ?, ?)",
                [(message_id, r.description, json.dumps(r.undo), _now()) for r in records],
            )
            self.conn.commit()

    def actions_from(self, message_id: int) -> list[UndoRecord]:
        """Changes made by the turn starting at message_id and every turn after it, oldest first."""
        with self.conn.lock:
            rows = self.conn.execute(
                "SELECT description, undo_json FROM chat_action_log WHERE message_id >= ? ORDER BY id", (message_id,)
            ).fetchall()
        return [UndoRecord(r["description"], json.loads(r["undo_json"])) for r in rows]

    def truncate_from(self, message_id: int) -> None:
        """Forget message_id and everything after it (their change records go with them)."""
        with self.conn.lock:
            self.conn.execute("DELETE FROM chat_messages WHERE id >= ?", (message_id,))
            self.conn.commit()

    def add_pending_deletes(self, reply_id: int, turn_id: int, items: list[tuple[ProposedAction, str]]) -> None:
        payload = [
            {"type": a.type.value, "local_id": a.local_id, "step_local_id": a.step_local_id, "description": d}
            for a, d in items
        ]
        with self.conn.lock:
            self.conn.execute(
                "INSERT INTO chat_pending_deletes (message_id, turn_id, actions_json, created_at) VALUES (?, ?, ?, ?)",
                (reply_id, turn_id, json.dumps(payload), _now()),
            )
            self.conn.commit()

    def pending_deletes(self) -> dict[int, PendingDeletes]:
        """Every reply still waiting for the user's OK, by reply id."""
        with self.conn.lock:
            rows = self.conn.execute("SELECT message_id, turn_id, actions_json FROM chat_pending_deletes").fetchall()
        pending = {}
        for row in rows:
            items = json.loads(row["actions_json"])
            actions = [
                ProposedAction(type=ActionType(i["type"]), local_id=i["local_id"], step_local_id=i["step_local_id"])
                for i in items
            ]
            pending[row["message_id"]] = PendingDeletes(
                row["message_id"], row["turn_id"], actions, [i["description"] for i in items]
            )
        return pending

    def resolve_pending(self, reply_id: int, outcome: str) -> None:
        """Note what became of a reply's proposed deletions at the end of the reply, so the
        AI sees the outcome in later turns, and stop waiting for them."""
        with self.conn.lock:
            self.conn.execute(
                "UPDATE chat_messages SET content = content || ? WHERE id = ?", (f"\n\n{outcome}", reply_id)
            )
            self.conn.execute("DELETE FROM chat_pending_deletes WHERE message_id = ?", (reply_id,))
            self.conn.commit()

    def clear(self) -> None:
        with self.conn.lock:
            self.conn.execute("DELETE FROM chat_messages")
            self.conn.commit()
