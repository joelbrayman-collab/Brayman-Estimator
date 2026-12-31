# Service work orders (V2 M3-A)

> [V2 field trial status · December 30](../operations/v2-field-trial-status.md) covers release 1152, Practice access and outstanding checks.

Service calls for companies that do repair and installation work without a construction project (V2-056 quick job, V2-058 service work orders, V2-059 urgent dispatch).

- **Data:** `service_work_orders` (company, customer, customer location, optional contact, summary, urgency, status, pricing mode, flat rate, assignee and start) and append-only `service_work_order_events`. Alembic revision `k0c3d6f9a2b4` (new empty tables only, after `j9b2c5e8f1a3`).
- **Rules:** every read and write is scoped to one company; customer, location and contact must belong to that company and the same customer; numbers `SC-0001` are unique per company; assigning warns when the person is booked within two hours (confirm to double-book); cancelling needs a reason and frees the slot but keeps the record; completion needs a pricing mode.
- **States:** Open → Scheduled → In progress → Waiting for customer → Customer confirmed → Completed; the customer may send it back to In progress; Cancelled from any state before confirmation.
- **Screens:** `/service`, `/service/new`, `/service/<id>` (office members only; Field wall unchanged).
- **Not yet built:** Field Today visibility and labour/parts entry against a call, customer confirmation signature, invoicing from a call (P7 link), recurrence, quick quote conversion. Tracked on V2-058, V2-059, V2-071 and V2-060.
