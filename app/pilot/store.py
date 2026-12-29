"""pilot-core ConversationStore on SQLAlchemy (PILOT-003 A3). Tenant = organization_id; every statement is also scoped by user.

``claim_tool_call`` is one conditional UPDATE (compare-and-set). The partial unique index on (tenant_id, idempotency_key)
for live statuses makes the database refuse a second live execution of one key, so the rule holds across workers.
"""

import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.pilot import PilotMessage, PilotSession, PilotToolCall
from pilot_core.contracts import Actor, AttachmentRef, ExecutionReceipt, Message, RecordRef, ToolCall


def _receipt(raw: str) -> Optional[ExecutionReceipt]:
    if not raw:
        return None
    d = json.loads(raw)
    return ExecutionReceipt(d["tool_call_id"], d["tool"], d["status"], d["summary"],
                            tuple(RecordRef(**r) for r in d.get("records", [])), tuple(d.get("problems", [])),
                            d.get("idempotency_key", ""), tuple(d.get("sources", [])))


def _owned(actor: Actor, session_id: str):
    return PilotSession.query.filter_by(id=session_id, organization_id=actor.tenant_id, user_id=actor.user_id,
                                        scope_id=actor.scope_id or "", deleted_at=None).first()


class SqlAlchemyConversationStore:
    def create_session(self, actor: Actor, title: str = "") -> str:
        sid = "s" + uuid.uuid4().hex
        now = datetime.utcnow()
        db.session.add(PilotSession(id=sid, organization_id=actor.tenant_id, user_id=actor.user_id,
                                    scope_id=actor.scope_id or "", title=title, created_at=now, updated_at=now))
        db.session.commit()
        return sid

    def get_session(self, actor: Actor, session_id: str) -> Optional[Dict[str, Any]]:
        s = _owned(actor, session_id)
        return None if s is None else {"id": s.id, "tenant_id": s.organization_id, "user_id": s.user_id,
                                       "scope_id": s.scope_id, "title": s.title, "created_at": s.created_at,
                                       "updated_at": s.updated_at}

    def list_sessions(self, actor: Actor, limit: int = 50) -> List[Dict[str, Any]]:
        rows = (PilotSession.query.filter_by(organization_id=actor.tenant_id, user_id=actor.user_id, scope_id=actor.scope_id or "", deleted_at=None)
                .order_by(PilotSession.updated_at.desc()).limit(limit).all())
        return [{"id": s.id, "title": s.title, "scope_id": s.scope_id, "updated_at": s.updated_at} for s in rows]

    def delete_session(self, actor: Actor, session_id: str) -> bool:
        if _owned(actor, session_id) is None:
            return False
        PilotMessage.query.filter_by(session_id=session_id).delete()
        PilotToolCall.query.filter_by(session_id=session_id).delete()
        PilotSession.query.filter_by(id=session_id).delete()
        db.session.commit()
        return True

    def append_message(self, actor: Actor, session_id: str, message: Message) -> Message:
        if _owned(actor, session_id) is None:
            raise KeyError("no such conversation")
        for _ in range(8):   # a concurrent append takes the next seq; the unique constraint tells us to retry
            last = (db.session.query(db.func.max(PilotMessage.seq)).filter_by(session_id=session_id).scalar() or 0)
            now = datetime.utcnow()
            row = PilotMessage(
                id="m" + uuid.uuid4().hex, session_id=session_id, seq=last + 1, role=message.role,
                content=message.content,
                tool_calls_json=json.dumps([{"id": c.id, "name": c.name, "arguments": dict(c.arguments)}
                                            for c in message.tool_calls]),
                tool_call_id=message.tool_call_id, attachments_json=json.dumps([a.__dict__ for a in message.attachments]),
                created_at=now)
            db.session.add(row)
            try:
                PilotSession.query.filter_by(id=session_id).update({"updated_at": now})
                db.session.commit()
                return Message(message.role, message.content, message.tool_calls, message.tool_call_id,
                               message.attachments, row.id, row.seq, now.isoformat())
            except IntegrityError:
                db.session.rollback()
        raise RuntimeError("could not append message")

    def list_messages(self, actor: Actor, session_id: str) -> List[Message]:
        if _owned(actor, session_id) is None:
            raise KeyError("no such conversation")
        out = []
        for r in PilotMessage.query.filter_by(session_id=session_id).order_by(PilotMessage.seq).all():
            out.append(Message(r.role, r.content,
                               tuple(ToolCall(c["id"], c["name"], c["arguments"]) for c in json.loads(r.tool_calls_json)),
                               r.tool_call_id, tuple(AttachmentRef(**a) for a in json.loads(r.attachments_json)),
                               r.id, r.seq, r.created_at.isoformat()))
        return out

    def record_tool_call(self, actor: Actor, session_id: str, call: ToolCall, status: str, idempotency_key: str,
                         receipt: Optional[ExecutionReceipt] = None) -> None:
        if _owned(actor, session_id) is None:
            raise KeyError("no such conversation")
        now = datetime.utcnow()
        row = PilotToolCall.query.filter_by(session_id=session_id, id=call.id).first()
        if row is None:
            row = PilotToolCall(id=call.id, session_id=session_id, tenant_id=actor.tenant_id, user_id=actor.user_id,
                                scope_id=actor.scope_id or "", tool=call.name, arguments_json=json.dumps(dict(call.arguments)),
                                created_at=now)
            db.session.add(row)
        row.status, row.idempotency_key, row.updated_at = status, idempotency_key, now
        row.receipt_json = json.dumps(receipt.as_dict()) if receipt else ""
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            raise

    @staticmethod
    def _row(r: PilotToolCall) -> Dict[str, Any]:
        return {"call": ToolCall(r.id, r.tool, json.loads(r.arguments_json)), "status": r.status,
                "idempotency_key": r.idempotency_key, "receipt": _receipt(r.receipt_json), "tenant_id": r.tenant_id,
                "session_id": r.session_id, "user_id": r.user_id, "scope_id": r.scope_id,
                "updated_at": r.updated_at.isoformat()}

    def get_tool_call(self, actor: Actor, session_id: str, tool_call_id: str) -> Optional[Dict[str, Any]]:
        if _owned(actor, session_id) is None:
            return None
        r = PilotToolCall.query.filter_by(session_id=session_id, id=tool_call_id).first()
        return self._row(r) if r else None

    def find_by_idempotency_key(self, actor: Actor, key: str) -> Optional[Dict[str, Any]]:
        if not key:
            return None
        r = (PilotToolCall.query.filter(PilotToolCall.tenant_id == actor.tenant_id,
                                        PilotToolCall.user_id == actor.user_id,
                                        PilotToolCall.scope_id == (actor.scope_id or ""),
                                        PilotToolCall.idempotency_key == key,
                                        PilotToolCall.status.in_(("verified", "executing"))).first())
        return self._row(r) if r else None

    def claim_tool_call(self, actor: Actor, session_id: str, tool_call_id: str, from_status: str, to_status: str) -> bool:
        if _owned(actor, session_id) is None:
            return False
        try:
            res = db.session.execute(
                update(PilotToolCall).where(PilotToolCall.session_id == session_id, PilotToolCall.id == tool_call_id,
                                            PilotToolCall.status == from_status)
                .values(status=to_status, updated_at=datetime.utcnow()))
            db.session.commit()
            return res.rowcount == 1
        except IntegrityError:   # another call already holds this idempotency key live
            db.session.rollback()
            return False

    def list_tool_calls_by_status(self, status: str, older_than_iso: str = "", tenant_id: str = "") -> List[Dict[str, Any]]:
        q = PilotToolCall.query.filter(PilotToolCall.status == status)
        if tenant_id:
            q = q.filter(PilotToolCall.tenant_id == tenant_id)
        if older_than_iso:
            q = q.filter(PilotToolCall.updated_at <= datetime.fromisoformat(older_than_iso.replace("Z", "")[:26]))
        return [self._row(r) for r in q.all()]
