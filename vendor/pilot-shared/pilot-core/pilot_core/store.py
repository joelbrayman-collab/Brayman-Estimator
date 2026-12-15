"""Reference in-memory ConversationStore. Used by tests and by Cursor's contract-compliant mocks; not for production.

It enforces the isolation rules every real adapter must enforce: a session is visible only to the same tenant AND user.
"""

from __future__ import annotations

import itertools
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pilot_core.contracts import Actor, ExecutionReceipt, Message, ToolCall


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class InMemoryConversationStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._messages: Dict[str, List[Message]] = {}
        self._calls: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def _own(self, actor: Actor, session_id: str) -> Optional[Dict[str, Any]]:
        row = self._sessions.get(session_id)
        if row and row["tenant_id"] == actor.tenant_id and row["user_id"] == actor.user_id:
            return row
        return None

    def create_session(self, actor, title=""):
        with self._lock:
            sid = "s%d" % next(self._ids)
            self._sessions[sid] = {"id": sid, "tenant_id": actor.tenant_id, "user_id": actor.user_id,
                                   "scope_id": actor.scope_id, "title": title, "created_at": _now(),
                                   "updated_at": _now()}
            self._messages[sid] = []
            self._calls[sid] = {}
            return sid

    def get_session(self, actor, session_id):
        row = self._own(actor, session_id)
        return dict(row) if row else None

    def list_sessions(self, actor, limit=50):
        rows = [dict(r) for r in self._sessions.values()
                if r["tenant_id"] == actor.tenant_id and r["user_id"] == actor.user_id]
        return sorted(rows, key=lambda r: r["updated_at"], reverse=True)[:limit]

    def append_message(self, actor, session_id, message):
        with self._lock:
            if self._own(actor, session_id) is None:
                raise KeyError("no such conversation")
            seq = len(self._messages[session_id]) + 1
            stored = Message(role=message.role, content=message.content, tool_calls=message.tool_calls,
                             tool_call_id=message.tool_call_id, attachments=message.attachments,
                             message_id="m%d" % next(self._ids), seq=seq, created_at=_now())
            self._messages[session_id].append(stored)
            self._sessions[session_id]["updated_at"] = _now()
            return stored

    def list_messages(self, actor, session_id):
        if self._own(actor, session_id) is None:
            raise KeyError("no such conversation")
        return list(self._messages[session_id])

    def record_tool_call(self, actor, session_id, call: ToolCall, status, idempotency_key,
                         receipt: Optional[ExecutionReceipt] = None):
        with self._lock:
            if self._own(actor, session_id) is None:
                raise KeyError("no such conversation")
            self._calls[session_id][call.id] = {"call": call, "status": status, "idempotency_key": idempotency_key,
                                                "receipt": receipt, "tenant_id": actor.tenant_id,
                                                "session_id": session_id, "user_id": actor.user_id,
                                                "scope_id": actor.scope_id, "updated_at": _now()}

    def get_tool_call(self, actor, session_id, tool_call_id):
        if self._own(actor, session_id) is None:
            return None
        row = self._calls[session_id].get(tool_call_id)
        return dict(row) if row else None

    def find_by_idempotency_key(self, actor, key):
        if not key:
            return None
        for sid, calls in self._calls.items():
            for row in calls.values():
                if row["tenant_id"] == actor.tenant_id and row["idempotency_key"] == key \
                        and row["status"] in ("verified", "executing"):
                    return dict(row)
        return None

    def claim_tool_call(self, actor, session_id, tool_call_id, from_status, to_status):
        with self._lock:
            if self._own(actor, session_id) is None:
                return False
            row = self._calls[session_id].get(tool_call_id)
            if row is None or row["status"] != from_status:
                return False
            if to_status == "executing" and self._key_busy(row, tool_call_id):
                return False
            row["status"] = to_status
            row["updated_at"] = _now()
            return True

    def _key_busy(self, row, tool_call_id):
        key = row["idempotency_key"]
        if not key:
            return False
        for calls in self._calls.values():
            for cid, other in calls.items():
                if cid != tool_call_id and other["tenant_id"] == row["tenant_id"] and other["idempotency_key"] == key \
                        and other["status"] in ("verified", "executing"):
                    return True
        return False

    def list_tool_calls_by_status(self, status, older_than_iso="", tenant_id=""):
        out = []
        for calls in self._calls.values():
            for row in calls.values():
                if row["status"] == status and (not tenant_id or row["tenant_id"] == tenant_id) \
                        and (not older_than_iso or row["updated_at"] <= older_than_iso):
                    out.append(dict(row))
        return out

    def delete_session(self, actor, session_id):
        with self._lock:
            if self._own(actor, session_id) is None:
                return False
            for d in (self._sessions, self._messages, self._calls):
                d.pop(session_id, None)
            return True
