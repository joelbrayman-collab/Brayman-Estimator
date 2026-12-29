"""PRE-M3-4 (ISOLATED, NOT IN THE ALEMBIC CHAIN, stacked on PRE-M3-3): a technician Part says where it came from, so a material
bought on a purchase order and ALSO entered by the technician as a Part is counted in service-call profit once.

Rehearsed only on a disposable synthetic database. It lives outside migrations/versions: `flask db upgrade` never sees it, the
active chain head is unchanged, nothing hosted is touched. No separate ledger is made: service_job_entries (the technician's own
records) gets two nullable columns and the existing posted receipt costs (project_direct_cost_actuals) stay the one place a
received material's cost is counted.

service_job_entries gains:
  part_source        NULL | 'STOCK' | 'PURCHASE_ORDER'    (set only on parts; decided when the office approves the part)
  purchase_order_id  the purchase order the part was bought on (foreign key RESTRICT); present exactly when part_source is
                     'PURCHASE_ORDER'
Rules the database itself enforces:
  * a part's source and purchase order are only for kind PART, and travel together (check constraints);
  * the purchase order must be in the same company and on the same service call as the entry (trigger);
  * once a part is APPROVED, once the call has a purchase order, it must say where it came from (trigger: approval without a
    source is refused, so no screen can silently count the same material twice);
  * a part's source cannot be changed after it was decided (trigger);
  * purchase_order_line (the line of that order the part was bought on) is only present with a purchase order; the adapter takes the
    one line of a one-line order and makes the office choose when the order has more, so a received line is never guessed.
Existing rows are untouched (both columns are NULL). Parked: the Office review screen does not yet ask the question; promoting this
into the chain needs the Owner's migration approval and a verified backup.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

TABLE = "service_job_entries"


def upgrade():
    op.execute("PRAGMA defer_foreign_keys = ON")
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}
    if "part_source" not in cols:
        with op.batch_alter_table(TABLE, recreate="always") as batch:
            batch.add_column(sa.Column("part_source", sa.String(16), nullable=True))
            batch.add_column(sa.Column("purchase_order_id", sa.Integer(), nullable=True))
            batch.create_foreign_key("fk_service_job_entries_purchase_order", "supplier_purchase_orders", ["purchase_order_id"], ["id"],
                                     ondelete="RESTRICT")
            batch.create_check_constraint("ck_service_job_entries_part_source", "part_source IS NULL OR part_source IN ('STOCK', 'PURCHASE_ORDER')")
            batch.create_check_constraint("ck_service_job_entries_part_source_pair",
                                          "(part_source IS 'PURCHASE_ORDER') = (purchase_order_id IS NOT NULL)")
            batch.create_check_constraint("ck_service_job_entries_part_source_kind", "part_source IS NULL OR kind = 'PART'")
            batch.create_index("ix_service_job_entries_purchase_order_id", ["purchase_order_id"])
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}
    if "purchase_order_line" not in cols:
        # which line of the purchase order the part was bought on: never guessed. A one-line order is that line; with more lines the
        # office chooses. Only a purchase-order part may carry one.
        with op.batch_alter_table(TABLE, recreate="always") as batch:
            batch.add_column(sa.Column("purchase_order_line", sa.Integer(), nullable=True))
            batch.create_check_constraint("ck_service_job_entries_po_line_needs_po", "purchase_order_line IS NULL OR purchase_order_id IS NOT NULL")
    op.execute("""
CREATE TRIGGER IF NOT EXISTS trg_sje_po_same_call_insert BEFORE INSERT ON service_job_entries
WHEN NEW.purchase_order_id IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM supplier_purchase_orders p WHERE p.id = NEW.purchase_order_id AND p.organization_id = NEW.organization_id
  AND p.service_work_order_id IS NEW.work_order_id)
BEGIN SELECT RAISE(ABORT, 'That purchase order is not on this service call.'); END""")
    op.execute("""
CREATE TRIGGER IF NOT EXISTS trg_sje_po_same_call_update BEFORE UPDATE OF purchase_order_id ON service_job_entries
WHEN NEW.purchase_order_id IS NOT NULL AND NOT EXISTS (
  SELECT 1 FROM supplier_purchase_orders p WHERE p.id = NEW.purchase_order_id AND p.organization_id = NEW.organization_id
  AND p.service_work_order_id IS NEW.work_order_id)
BEGIN SELECT RAISE(ABORT, 'That purchase order is not on this service call.'); END""")
    op.execute("""
CREATE TRIGGER IF NOT EXISTS trg_sje_source_decided_once BEFORE UPDATE OF part_source, purchase_order_id, purchase_order_line ON service_job_entries
WHEN OLD.part_source IS NOT NULL AND (NEW.part_source IS NOT OLD.part_source OR NEW.purchase_order_id IS NOT OLD.purchase_order_id
  OR NEW.purchase_order_line IS NOT OLD.purchase_order_line)
BEGIN SELECT RAISE(ABORT, 'Where this part came from was already decided.'); END""")
    op.execute("""
CREATE TRIGGER IF NOT EXISTS trg_sje_part_needs_source BEFORE UPDATE OF status ON service_job_entries
WHEN NEW.status = 'APPROVED' AND NEW.kind = 'PART' AND NEW.part_source IS NULL AND EXISTS (
  SELECT 1 FROM supplier_purchase_orders p WHERE p.service_work_order_id = NEW.work_order_id AND p.organization_id = NEW.organization_id
  AND p.status != 'CANCELLED')
BEGIN SELECT RAISE(ABORT, 'Say where this part came from: stock, or the purchase order it was bought on.'); END""")


def downgrade():
    raise NotImplementedError("Parked: the rebuild is not reversed automatically; restore from the verified backup.")
