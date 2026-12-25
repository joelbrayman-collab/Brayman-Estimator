"""V2 wave M3-A: service work orders and their event history (new empty tables only)

Revision ID: k0c3d6f9a2b4
Revises: j9b2c5e8f1a3
Create Date: 2026-12-25
"""

from alembic import op
import sqlalchemy as sa

revision = "k0c3d6f9a2b4"
down_revision = "j9b2c5e8f1a3"
branch_labels = None
depends_on = None

_STATUSES = "'OPEN', 'SCHEDULED', 'IN_PROGRESS', 'AWAITING_APPROVAL', 'CONFIRMED', 'COMPLETED', 'CANCELLED'"


def upgrade():
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "service_work_orders" not in tables:
        op.create_table(
            "service_work_orders",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("number", sa.String(30), nullable=False),
            sa.Column("client_id", sa.Integer, sa.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("location_id", sa.Integer, sa.ForeignKey("client_locations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("contact_id", sa.Integer, sa.ForeignKey("client_contacts.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("summary", sa.String(300), nullable=False),
            sa.Column("details", sa.Text, nullable=False, server_default=""),
            sa.Column("urgency", sa.String(10), nullable=False, server_default="NORMAL"),
            sa.Column("status", sa.String(20), nullable=False, server_default="OPEN"),
            sa.Column("pricing_mode", sa.String(20), nullable=True),
            sa.Column("flat_rate_amount", sa.Numeric(14, 2), nullable=True),
            sa.Column("scheduled_start", sa.DateTime, nullable=True),
            sa.Column("assigned_user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("assigned_name", sa.String(160), nullable=True),
            sa.Column("cancel_reason", sa.String(500), nullable=True),
            sa.Column("created_by_name", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime, nullable=False),
            sa.Column("updated_at", sa.DateTime, nullable=False),
            sa.UniqueConstraint("organization_id", "number", name="uq_service_work_orders_number"),
            sa.CheckConstraint(f"status IN ({_STATUSES})", name="ck_service_work_orders_status"),
            sa.CheckConstraint("urgency IN ('NORMAL', 'URGENT')", name="ck_service_work_orders_urgency"),
            sa.CheckConstraint("pricing_mode IS NULL OR pricing_mode IN ('FLAT_RATE', 'TIME_MATERIALS')",
                               name="ck_service_work_orders_pricing"),
            sa.CheckConstraint("(status = 'CANCELLED') = (cancel_reason IS NOT NULL)", name="ck_service_work_orders_cancel_pair"),
        )
        op.create_index("ix_service_work_orders_organization_id", "service_work_orders", ["organization_id"])
        op.create_index("ix_service_work_orders_client_id", "service_work_orders", ["client_id"])
        op.create_index("ix_service_work_orders_location_id", "service_work_orders", ["location_id"])
    if "service_work_order_events" not in tables:
        op.create_table(
            "service_work_order_events",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("work_order_id", sa.Integer, sa.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("action", sa.String(60), nullable=False),
            sa.Column("from_status", sa.String(20), nullable=True),
            sa.Column("to_status", sa.String(20), nullable=True),
            sa.Column("note", sa.String(500), nullable=True),
            sa.Column("actor_name", sa.String(160), nullable=False),
            sa.Column("occurred_at", sa.DateTime, nullable=False),
        )
        op.create_index("ix_service_work_order_events_organization_id", "service_work_order_events", ["organization_id"])
        op.create_index("ix_service_work_order_events_work_order_id", "service_work_order_events", ["work_order_id"])


def downgrade():
    # Deliberately a no-op: service records are business history and are never dropped by a migration.
    pass
