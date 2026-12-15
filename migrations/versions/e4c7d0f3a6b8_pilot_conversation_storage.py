"""PILOT conversation storage and PILOT usage ledger

Revision ID: e4c7d0f3a6b8
Revises: d3b6c9e2f5a7
Create Date: 2026-12-15

Approved: PILOT-003 D3 (Joel; tables pilot_sessions, pilot_messages, pilot_tool_calls with an approved Alembic
migration) and the Gate 2 direction (separate PILOT budget). Four NEW tables; no existing table or row is touched.
The partial unique index on pilot_tool_calls lets the database refuse a second live execution of one idempotency key.
Downgrade drops the four tables (PILOT history is lost; recovery is the pre-migration backup).
"""

from alembic import op
import sqlalchemy as sa

revision = "e4c7d0f3a6b8"
down_revision = "d3b6c9e2f5a7"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "pilot_sessions",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("user_id", sa.String(50), nullable=False),
        sa.Column("scope_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime()),
    )
    op.create_index("ix_pilot_sessions_owner", "pilot_sessions", ["organization_id", "user_id", "updated_at"])
    op.create_table(
        "pilot_messages",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("session_id", sa.String(40), sa.ForeignKey("pilot_sessions.id"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("tool_calls_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("tool_call_id", sa.String(80), nullable=False, server_default=""),
        sa.Column("attachments_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("session_id", "seq", name="uq_pilot_messages_session_seq"),
    )
    op.create_index("ix_pilot_messages_session_id", "pilot_messages", ["session_id"])
    op.create_table(
        "pilot_tool_calls",
        sa.Column("id", sa.String(80), primary_key=True),
        sa.Column("session_id", sa.String(40), sa.ForeignKey("pilot_sessions.id"), primary_key=True),
        sa.Column("tenant_id", sa.String(50), nullable=False),
        sa.Column("user_id", sa.String(50), nullable=False),
        sa.Column("scope_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("tool", sa.String(80), nullable=False),
        sa.Column("arguments_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("idempotency_key", sa.String(200), nullable=False, server_default=""),
        sa.Column("receipt_json", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    where = sa.text("status IN ('executing','verified') AND idempotency_key <> ''")
    op.create_index("uq_pilot_tool_calls_live_key", "pilot_tool_calls", ["tenant_id", "idempotency_key"], unique=True,
                    sqlite_where=where, postgresql_where=where)
    op.create_index("ix_pilot_tool_calls_status", "pilot_tool_calls", ["status", "updated_at"])
    op.create_table(
        "pilot_usage",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("user_id", sa.String(50), nullable=False),
        sa.Column("session_id", sa.String(40), nullable=False, server_default=""),
        sa.Column("model", sa.String(120), nullable=False, server_default=""),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_pilot_usage_org_month", "pilot_usage", ["organization_id", "created_at"])


def downgrade():
    op.drop_index("ix_pilot_usage_org_month", table_name="pilot_usage")
    op.drop_table("pilot_usage")
    op.drop_index("ix_pilot_tool_calls_status", table_name="pilot_tool_calls")
    op.drop_index("uq_pilot_tool_calls_live_key", table_name="pilot_tool_calls")
    op.drop_table("pilot_tool_calls")
    op.drop_index("ix_pilot_messages_session_id", table_name="pilot_messages")
    op.drop_table("pilot_messages")
    op.drop_index("ix_pilot_sessions_owner", table_name="pilot_sessions")
    op.drop_table("pilot_sessions")
