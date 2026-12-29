# PRE-M3-1 (isolated, not in the migration chain)

`pre_m3_1_signing_source.py` is the M3 revision for the three-way signing source. It is NOT under `migrations/versions`, so
`flask db upgrade` never runs it. It is exercised only by `tests/test_v2_pre_m3_1_signing_source_rehearsal.py`, on a
disposable synthetic SQLite database built from the current models.

Parked until the Owner approves wave M3 (and a verified backup exists): the table rebuild of `signing_requests` on any hosted
database. Nothing hosted is changed by this directory.

# PRE-M3-3 (isolated, not in the migration chain)

`pre_m3_3_service_purchasing.py` gives purchasing ONE scoped work target (a project OR a service call) on material_requirements,
supplier_request_shares, supplier_purchase_orders, delivery_confirmations and project_direct_cost_actuals (plus a unique
delivery-to-posted-cost link). `app/services/service_purchasing.py` is its source adapter and refuses every service step until the
columns exist. It is exercised only by `tests/test_v2_pre_m3_3_service_purchasing_rehearsal.py` on a disposable synthetic SQLite
database. Parked: applying it to any hosted database (Owner migration approval and a verified backup). Named gap: the phone receipt
photo (field_receipts, field_capture_events) still requires a project.

## PRE-M3-4: part source (service-call profit counts a received material once)
`pre_m3_4_service_part_source.py`, stacked on PRE-M3-3, isolated and rehearsal-only (not in `migrations/versions`; the active head
is unchanged). `service_job_entries` gains `part_source` (STOCK or PURCHASE_ORDER) and `purchase_order_id`. A part bought on a
purchase order is costed by its posted receipt; the technician's Part for it carries the price only. The database refuses approving a
part without a source once the call has a purchase order, a purchase order from another call or company, and any later change of the
source. `app/services/service_receipt_profit.py` is the adapter (`approve_part`, `profit`); it refuses until the columns exist.
Rehearsal: `tests/test_v2_pre_m3_4_service_part_source_rehearsal.py`. Parked: the Office review screen does not yet ask where a part
came from; quantity used against quantity received is not compared; the Postgres rebuild is not rehearsed.
