"""PRE-M3-1 (ISOLATED, NOT IN THE ALEMBIC CHAIN): signing_requests takes a three-way source.

Revision of the signing source for migration wave M3. It lives outside migrations/versions on purpose: nothing here runs on
any hosted database, and `flask db upgrade` never sees it. It is rehearsed only on a disposable synthetic database
(tests/test_v2_pre_m3_1_signing_source_rehearsal.py). Promoting it into the chain needs the Owner's M3 migration approval,
and on a hosted database the table rebuild in step 1 is the one step that is NOT run without a verified backup and that
approval (parked).

What it does, in this order, every step re-runnable:
  1. REBUILD signing_requests (SQLite batch, copy-and-swap, every row and column preserved): project_id becomes nullable and
     service_work_order_id / quick_quote_id are added (nullable, foreign keys to their parents, RESTRICT).
  2. Add ck_signing_requests_one_source: exactly one of the three source columns is set; a Quick Quote source is only
     allowed on a QUOTATION and a service-call source only on QUOTATION or CHANGE_ORDER. Existing rows (all project-sourced)
     satisfy it.
  3. Create signing_source_links (append-only): after a Quick Quote becomes a project or service call, a link row says so.
     The signed request is never edited.
  4. Evidence triggers: once a request is EXECUTED its source, frozen artifact and consent cannot change; frozen and executed
     artifact hashes can never be updated; link rows cannot be updated or deleted.
Estimate.project_id is not touched and stays mandatory.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

ONE_SOURCE = ("((project_id IS NOT NULL) + (service_work_order_id IS NOT NULL) + (quick_quote_id IS NOT NULL)) = 1 "
              "AND (quick_quote_id IS NULL OR document_family = 'QUOTATION') "
              "AND (service_work_order_id IS NULL OR document_family IN ('QUOTATION', 'CHANGE_ORDER'))")

TRIGGERS = (
    ("trg_signing_requests_executed_source_frozen", """
CREATE TRIGGER IF NOT EXISTS trg_signing_requests_executed_source_frozen
BEFORE UPDATE OF project_id, service_work_order_id, quick_quote_id, frozen_artifact_id, consent_version_id,
                 document_family, source_record_id, organization_id ON signing_requests
WHEN OLD.status = 'EXECUTED'
BEGIN SELECT RAISE(ABORT, 'An executed signing request cannot change its source or evidence.'); END"""),
    ("trg_signing_frozen_artifacts_hash_fixed", """
CREATE TRIGGER IF NOT EXISTS trg_signing_frozen_artifacts_hash_fixed
BEFORE UPDATE OF sha256, storage_key ON signing_frozen_artifacts
BEGIN SELECT RAISE(ABORT, 'A frozen signing artifact cannot be changed.'); END"""),
    ("trg_signing_executed_artifacts_hash_fixed", """
CREATE TRIGGER IF NOT EXISTS trg_signing_executed_artifacts_hash_fixed
BEFORE UPDATE OF sha256, storage_key ON signing_executed_artifacts
BEGIN SELECT RAISE(ABORT, 'An executed signing artifact cannot be changed.'); END"""),
    ("trg_signing_source_links_no_update", """
CREATE TRIGGER IF NOT EXISTS trg_signing_source_links_no_update
BEFORE UPDATE ON signing_source_links
BEGIN SELECT RAISE(ABORT, 'A signing source link is never edited.'); END"""),
    ("trg_signing_source_links_no_delete", """
CREATE TRIGGER IF NOT EXISTS trg_signing_source_links_no_delete
BEFORE DELETE ON signing_source_links
BEGIN SELECT RAISE(ABORT, 'A signing source link is never deleted.'); END"""),
)


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    cols = {c["name"] for c in inspector.get_columns("signing_requests")}
    if "service_work_order_id" not in cols:
        with op.batch_alter_table("signing_requests", recreate="always") as batch:
            batch.alter_column("project_id", existing_type=sa.Integer(), nullable=True)
            batch.add_column(sa.Column("service_work_order_id", sa.Integer(), nullable=True))
            batch.add_column(sa.Column("quick_quote_id", sa.Integer(), nullable=True))
            batch.create_foreign_key("fk_signing_requests_service_work_order", "service_work_orders",
                                     ["service_work_order_id"], ["id"], ondelete="RESTRICT")
            batch.create_foreign_key("fk_signing_requests_quick_quote", "quick_quotes", ["quick_quote_id"], ["id"],
                                     ondelete="RESTRICT")
            batch.create_check_constraint("ck_signing_requests_one_source", ONE_SOURCE)
            batch.create_index("ix_signing_requests_service_work_order_id", ["service_work_order_id"])
            batch.create_index("ix_signing_requests_quick_quote_id", ["quick_quote_id"])
    if "signing_source_links" not in tables:
        op.create_table(
            "signing_source_links",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("signing_request_id", sa.Integer(), sa.ForeignKey("signing_requests.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("quick_quote_id", sa.Integer(), sa.ForeignKey("quick_quotes.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("service_work_order_id", sa.Integer(), sa.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("linked_by_identifier", sa.String(150), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.CheckConstraint("(project_id IS NOT NULL) + (service_work_order_id IS NOT NULL) = 1", name="ck_signing_source_links_one_target"),
            sa.UniqueConstraint("signing_request_id", name="uq_signing_source_links_request"),
        )
    for _name, sql in TRIGGERS:
        op.execute(sql)


def downgrade():
    raise NotImplementedError("Parked: the rebuild is not reversed automatically; restore from the verified backup.")
