"""Durable ConversationStore on SQLite (MatterHeader convention: ``CREATE TABLE IF NOT EXISTS``, no Alembic).

Standard library only. The connection factory is injected so the host app can supply its own owned connection
(MatterHeader: ``sqlite_lifecycle.connect_owned``). Every statement is scoped by tenant AND user. ``claim_tool_call`` is
one ``BEGIN IMMEDIATE`` transaction, so two requests (threads or workers) can never both win a confirmation, and it
refuses to start a second execution for an idempotency key that is already executing or verified in the tenant.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from pilot_core.contracts import (Actor, AttachmentRef, ExecutionReceipt, Message, RecordRef, ToolCall)

SCHEMA = """
CREATE TABLE IF NOT EXISTS pilot_sessions (
    id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, scope_id TEXT,
    title TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_pilot_sessions_owner ON pilot_sessions (tenant_id, user_id, updated_at);
CREATE TABLE IF NOT EXISTS pilot_messages (
    id TEXT PRIMARY KEY, session_id TEXT NOT NULL, seq INTEGER NOT NULL, role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '', tool_calls_json TEXT NOT NULL DEFAULT '[]', tool_call_id TEXT NOT NULL DEFAULT '',
    attachments_json TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL,
    UNIQUE (session_id, seq)
);
CREATE TABLE IF NOT EXISTS pilot_tool_calls (
    id TEXT NOT NULL, session_id TEXT NOT NULL, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL, scope_id TEXT,
    tool TEXT NOT NULL, arguments_json TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL,
    idempotency_key TEXT NOT NULL DEFAULT '', receipt_json TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (session_id, id)
);
CREATE INDEX IF NOT EXISTS idx_pilot_calls_key ON pilot_tool_calls (tenant_id, idempotency_key);
CREATE INDEX IF NOT EXISTS idx_pilot_calls_status ON pilot_tool_calls (status, updated_at);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _receipt_from_json(raw: str) -> Optional[ExecutionReceipt]:
    if not raw:
        return None
    d = json.loads(raw)
    return ExecutionReceipt(d["tool_call_id"], d["tool"], d["status"], d["summary"],
                            tuple(RecordRef(**r) for r in d.get("records", [])), tuple(d.get("problems", [])),
                            d.get("idempotency_key", ""), tuple(d.get("sources", [])))


class SqliteConversationStore:
    def __init__(self, connect: Callable[[], sqlite3.Connection]):
        self._connect = connect
        self._ready = False
        self._lock = threading.Lock()

    # -- plumbing
    def _conn(self) -> sqlite3.Connection:
        conn = self._connect()
        conn.row_factory = sqlite3.Row
        return conn

    def ensure_schema(self) -> None:
        with self._lock:
            conn = self._conn()
            try:
                conn.executescript(SCHEMA)
                conn.commit()
            finally:
                conn.close()
            self._ready = True

    def _c(self) -> sqlite3.Connection:
        if not self._ready:
            self.ensure_schema()
        return self._conn()

    @staticmethod
    def _own(conn, actor: Actor, session_id: str):
        return conn.execute("SELECT * FROM pilot_sessions WHERE id=? AND tenant_id=? AND user_id=? AND deleted_at IS NULL",
                            (session_id, actor.tenant_id, actor.user_id)).fetchone()

    # -- sessions
    def create_session(self, actor, title=""):
        sid = "s" + uuid.uuid4().hex
        conn = self._c()
        try:
            conn.execute("INSERT INTO pilot_sessions (id,tenant_id,user_id,scope_id,title,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                         (sid, actor.tenant_id, actor.user_id, actor.scope_id, title, _now(), _now()))
            conn.commit()
        finally:
            conn.close()
        return sid

    def get_session(self, actor, session_id):
        conn = self._c()
        try:
            row = self._own(conn, actor, session_id)
            return dict(row) if row else None
        finally:
            conn.close()

    def list_sessions(self, actor, limit=50):
        conn = self._c()
        try:
            rows = conn.execute("SELECT * FROM pilot_sessions WHERE tenant_id=? AND user_id=? AND deleted_at IS NULL "
                                "ORDER BY updated_at DESC LIMIT ?", (actor.tenant_id, actor.user_id, limit)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def delete_session(self, actor, session_id):
        conn = self._c()
        try:
            if self._own(conn, actor, session_id) is None:
                return False
            conn.execute("DELETE FROM pilot_messages WHERE session_id=?", (session_id,))
            conn.execute("DELETE FROM pilot_tool_calls WHERE session_id=?", (session_id,))
            conn.execute("DELETE FROM pilot_sessions WHERE id=?", (session_id,))
            conn.commit()
            return True
        finally:
            conn.close()

    # -- messages
    def append_message(self, actor, session_id, message):
        conn = self._c()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if self._own(conn, actor, session_id) is None:
                conn.rollback()
                raise KeyError("no such conversation")
            seq = conn.execute("SELECT COALESCE(MAX(seq),0)+1 FROM pilot_messages WHERE session_id=?", (session_id,)).fetchone()[0]
            mid = "m" + uuid.uuid4().hex
            now = _now()
            conn.execute("INSERT INTO pilot_messages (id,session_id,seq,role,content,tool_calls_json,tool_call_id,attachments_json,created_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?)",
                         (mid, session_id, seq, message.role, message.content,
                          json.dumps([{"id": c.id, "name": c.name, "arguments": dict(c.arguments)} for c in message.tool_calls]),
                          message.tool_call_id, json.dumps([a.__dict__ for a in message.attachments]), now))
            conn.execute("UPDATE pilot_sessions SET updated_at=? WHERE id=?", (now, session_id))
            conn.commit()
            return Message(message.role, message.content, message.tool_calls, message.tool_call_id, message.attachments,
                           mid, seq, now)
        finally:
            conn.close()

    def list_messages(self, actor, session_id):
        conn = self._c()
        try:
            if self._own(conn, actor, session_id) is None:
                raise KeyError("no such conversation")
            out = []
            for r in conn.execute("SELECT * FROM pilot_messages WHERE session_id=? ORDER BY seq", (session_id,)):
                out.append(Message(r["role"], r["content"],
                                   tuple(ToolCall(c["id"], c["name"], c["arguments"]) for c in json.loads(r["tool_calls_json"])),
                                   r["tool_call_id"], tuple(AttachmentRef(**a) for a in json.loads(r["attachments_json"])),
                                   r["id"], r["seq"], r["created_at"]))
            return out
        finally:
            conn.close()

    # -- tool calls
    def record_tool_call(self, actor, session_id, call, status, idempotency_key, receipt: Optional[ExecutionReceipt] = None):
        conn = self._c()
        try:
            if self._own(conn, actor, session_id) is None:
                raise KeyError("no such conversation")
            now = _now()
            conn.execute(
                "INSERT INTO pilot_tool_calls (id,session_id,tenant_id,user_id,scope_id,tool,arguments_json,status,idempotency_key,receipt_json,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(session_id,id) DO UPDATE SET status=excluded.status, "
                "receipt_json=excluded.receipt_json, updated_at=excluded.updated_at",
                (call.id, session_id, actor.tenant_id, actor.user_id, actor.scope_id, call.name,
                 json.dumps(dict(call.arguments)), status, idempotency_key,
                 json.dumps(receipt.as_dict()) if receipt else "", now, now))
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _row(r) -> Dict[str, Any]:
        return {"call": ToolCall(r["id"], r["tool"], json.loads(r["arguments_json"])), "status": r["status"],
                "idempotency_key": r["idempotency_key"], "receipt": _receipt_from_json(r["receipt_json"]),
                "tenant_id": r["tenant_id"], "session_id": r["session_id"], "user_id": r["user_id"],
                "scope_id": r["scope_id"], "updated_at": r["updated_at"]}

    def get_tool_call(self, actor, session_id, tool_call_id):
        conn = self._c()
        try:
            if self._own(conn, actor, session_id) is None:
                return None
            r = conn.execute("SELECT * FROM pilot_tool_calls WHERE session_id=? AND id=?", (session_id, tool_call_id)).fetchone()
            return self._row(r) if r else None
        finally:
            conn.close()

    def find_by_idempotency_key(self, actor, key):
        if not key:
            return None
        conn = self._c()
        try:
            r = conn.execute("SELECT * FROM pilot_tool_calls WHERE tenant_id=? AND idempotency_key=? "
                             "AND status IN ('verified','executing') LIMIT 1", (actor.tenant_id, key)).fetchone()
            return self._row(r) if r else None
        finally:
            conn.close()

    def claim_tool_call(self, actor, session_id, tool_call_id, from_status, to_status):
        conn = self._c()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if self._own(conn, actor, session_id) is None:
                conn.rollback()
                return False
            r = conn.execute("SELECT * FROM pilot_tool_calls WHERE session_id=? AND id=?", (session_id, tool_call_id)).fetchone()
            if r is None or r["status"] != from_status:
                conn.rollback()
                return False
            if to_status == "executing" and r["idempotency_key"]:
                busy = conn.execute("SELECT 1 FROM pilot_tool_calls WHERE tenant_id=? AND idempotency_key=? AND NOT (session_id=? AND id=?) "
                                    "AND status IN ('verified','executing') LIMIT 1",
                                    (r["tenant_id"], r["idempotency_key"], session_id, tool_call_id)).fetchone()
                if busy:
                    conn.rollback()
                    return False
            conn.execute("UPDATE pilot_tool_calls SET status=?, updated_at=? WHERE session_id=? AND id=?",
                         (to_status, _now(), session_id, tool_call_id))
            conn.commit()
            return True
        finally:
            conn.close()

    def list_tool_calls_by_status(self, status, older_than_iso="", tenant_id=""):
        conn = self._c()
        try:
            sql, args = "SELECT * FROM pilot_tool_calls WHERE status=?", [status]
            if older_than_iso:
                sql += " AND updated_at<=?"; args.append(older_than_iso)
            if tenant_id:
                sql += " AND tenant_id=?"; args.append(tenant_id)
            return [self._row(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()
