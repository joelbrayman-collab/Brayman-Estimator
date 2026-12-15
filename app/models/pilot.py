"""PILOT conversation storage (PILOT-003 D3, approved by Joel; Alembic revision e4c7d0f3a6b8).

Tables: pilot_sessions, pilot_messages, pilot_tool_calls (D3) and pilot_usage (the separate, configurable PILOT budget
approved at PILOT-003 Gate 2; it does not touch the estimating assistant's budget or its table).
``organization_id`` is the tenant. Every read is scoped by organization AND user; see app/pilot/store.py.
"""

from datetime import datetime

from app import db


class PilotSession(db.Model):
    __tablename__ = "pilot_sessions"
    __table_args__ = (db.Index("ix_pilot_sessions_owner", "organization_id", "user_id", "updated_at"),)

    id = db.Column(db.String(40), primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id"), nullable=False)
    user_id = db.Column(db.String(50), nullable=False)
    scope_id = db.Column(db.String(120), nullable=False, default="")
    title = db.Column(db.String(200), nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    deleted_at = db.Column(db.DateTime)


class PilotMessage(db.Model):
    __tablename__ = "pilot_messages"
    __table_args__ = (db.UniqueConstraint("session_id", "seq", name="uq_pilot_messages_session_seq"),)

    id = db.Column(db.String(40), primary_key=True)
    session_id = db.Column(db.String(40), db.ForeignKey("pilot_sessions.id"), nullable=False, index=True)
    seq = db.Column(db.Integer, nullable=False)
    role = db.Column(db.String(20), nullable=False)
    content = db.Column(db.Text, nullable=False, default="")
    tool_calls_json = db.Column(db.Text, nullable=False, default="[]")
    tool_call_id = db.Column(db.String(80), nullable=False, default="")
    attachments_json = db.Column(db.Text, nullable=False, default="[]")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class PilotToolCall(db.Model):
    __tablename__ = "pilot_tool_calls"
    # One live execution per idempotency key in a tenant, enforced by the database itself (works on SQLite and Postgres).
    __table_args__ = (
        db.Index("uq_pilot_tool_calls_live_key", "tenant_id", "idempotency_key", unique=True,
                 sqlite_where=db.text("status IN ('executing','verified') AND idempotency_key <> ''"),
                 postgresql_where=db.text("status IN ('executing','verified') AND idempotency_key <> ''")),
        db.Index("ix_pilot_tool_calls_status", "status", "updated_at"),
    )

    id = db.Column(db.String(80), primary_key=True)
    session_id = db.Column(db.String(40), db.ForeignKey("pilot_sessions.id"), primary_key=True)
    tenant_id = db.Column(db.String(50), nullable=False)
    user_id = db.Column(db.String(50), nullable=False)
    scope_id = db.Column(db.String(120), nullable=False, default="")
    tool = db.Column(db.String(80), nullable=False)
    arguments_json = db.Column(db.Text, nullable=False, default="{}")
    status = db.Column(db.String(30), nullable=False)
    idempotency_key = db.Column(db.String(200), nullable=False, default="")
    receipt_json = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class PilotUsage(db.Model):
    __tablename__ = "pilot_usage"
    __table_args__ = (db.Index("ix_pilot_usage_org_month", "organization_id", "created_at"),)

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id"), nullable=False)
    user_id = db.Column(db.String(50), nullable=False)
    session_id = db.Column(db.String(40), nullable=False, default="")
    model = db.Column(db.String(120), nullable=False, default="")
    input_tokens = db.Column(db.Integer, nullable=False, default=0)
    output_tokens = db.Column(db.Integer, nullable=False, default=0)
    cost_cents = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
