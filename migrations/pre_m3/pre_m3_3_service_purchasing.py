"""PRE-M3-3 (ISOLATED, NOT IN THE ALEMBIC CHAIN): purchasing takes ONE scoped work target, a project OR a service call.

Rehearsed only on a disposable synthetic database (tests/test_v2_pre_m3_3_service_purchasing_rehearsal.py). It lives outside
migrations/versions: `flask db upgrade` never sees it, the active chain head is unchanged, nothing hosted is touched. Promoting it
needs the Owner's migration approval and a verified backup (the table rebuilds below are the parked step).

For each of material_requirements, supplier_request_shares, supplier_purchase_orders, delivery_confirmations and
project_direct_cost_actuals, in this order, every step re-runnable:
  1. REBUILD the table (SQLite batch, copy-and-swap, every row and column kept): project_id becomes nullable and
     service_work_order_id is added (nullable, foreign key RESTRICT, indexed).
  2. Add ck_<table>_one_target: exactly one of project_id / service_work_order_id. Every existing row is project-sourced, so it
     already satisfies the rule: old project reads and the approvals tied to them are untouched.
project_direct_cost_actuals also gains purchase_order_id and a UNIQUE delivery_confirmation_id (a delivery is posted to cost at
most once) and may now have source DELIVERY_CONFIRMATION besides OFFICE_MANUAL.
  3. Triggers: a new row's service call must be in the SAME company (cross-company is refused by the database); a purchase order
     must have the same company and target as its request, a delivery the same as its order, a posted cost the same as its order.
Not changed (named gap): field_receipts and field_capture_events (the phone receipt photo) still require a project.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLES = ("material_requirements", "supplier_request_shares", "supplier_purchase_orders", "delivery_confirmations",
          "project_direct_cost_actuals")
ONE_TARGET = "((project_id IS NOT NULL) + (service_work_order_id IS NOT NULL)) = 1"


def _rebuild(table, extra=None):
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
    if "service_work_order_id" in cols:
        return
    with op.batch_alter_table(table, recreate="always") as batch:
        batch.alter_column("project_id", existing_type=sa.Integer(), nullable=True)
        batch.add_column(sa.Column("service_work_order_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(f"fk_{table}_service_work_order", "service_work_orders", ["service_work_order_id"], ["id"],
                                 ondelete="RESTRICT")
        batch.create_check_constraint(f"ck_{table}_one_target", ONE_TARGET)
        batch.create_index(f"ix_{table}_service_work_order_id", ["service_work_order_id"])
        if extra:
            extra(batch)


def _direct_cost_extra(batch):
    batch.add_column(sa.Column("purchase_order_id", sa.Integer(), nullable=True))
    batch.add_column(sa.Column("delivery_confirmation_id", sa.Integer(), nullable=True))
    batch.create_foreign_key("fk_pdca_purchase_order", "supplier_purchase_orders", ["purchase_order_id"], ["id"], ondelete="RESTRICT")
    batch.create_foreign_key("fk_pdca_delivery_confirmation", "delivery_confirmations", ["delivery_confirmation_id"], ["id"],
                             ondelete="RESTRICT")
    batch.create_unique_constraint("uq_pdca_delivery_confirmation", ["delivery_confirmation_id"])
    batch.drop_constraint("ck_project_direct_cost_actuals_source", type_="check")
    batch.create_check_constraint("ck_project_direct_cost_actuals_source", "source IN ('OFFICE_MANUAL', 'DELIVERY_CONFIRMATION')")
    batch.create_check_constraint("ck_pdca_delivery_source", "delivery_confirmation_id IS NULL OR source = 'DELIVERY_CONFIRMATION'")


def _same_target(child, parent_table, parent_col):
    """New child row must carry its parent's company and target."""
    return f"""
CREATE TRIGGER IF NOT EXISTS trg_{child}_same_target_as_{parent_table}
BEFORE INSERT ON {child}
WHEN NEW.{parent_col} IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM {parent_table} p WHERE p.id = NEW.{parent_col} AND p.organization_id = NEW.organization_id
  AND p.project_id IS NEW.project_id AND p.service_work_order_id IS NEW.service_work_order_id)
BEGIN SELECT RAISE(ABORT, 'This record must be in the same company and for the same work as the one it follows.'); END"""


def _same_company(table):
    return f"""
CREATE TRIGGER IF NOT EXISTS trg_{table}_service_call_same_company
BEFORE INSERT ON {table}
WHEN NEW.service_work_order_id IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM service_work_orders w WHERE w.id = NEW.service_work_order_id AND w.organization_id = NEW.organization_id)
BEGIN SELECT RAISE(ABORT, 'That service call is not in this company.'); END"""


def upgrade():
    op.execute("PRAGMA defer_foreign_keys = ON")      # rows in children keep pointing at the rebuilt parent by name
    for table in TABLES:
        _rebuild(table, _direct_cost_extra if table == "project_direct_cost_actuals" else None)
    for table in TABLES:
        op.execute(_same_company(table))
    op.execute(_same_target("supplier_purchase_orders", "supplier_request_shares", "share_id"))
    op.execute(_same_target("delivery_confirmations", "supplier_purchase_orders", "order_id"))
    op.execute(_same_target("project_direct_cost_actuals", "supplier_purchase_orders", "purchase_order_id"))


def downgrade():
    raise NotImplementedError("Parked: the rebuild is not reversed automatically; restore from the verified backup.")
