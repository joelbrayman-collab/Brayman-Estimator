# CalibraytAI V2 user manual supplement — site corrections, purchase orders and retries

> [V2 field trial status · December 30](v2-field-trial-status.md) covers release 1152, Practice access and outstanding checks.

For Office staff practising with fictional records in the isolated test site.

## Correcting a customer's site address

1. Customers → the customer → Contacts and sites → **Edit** beside the site.
2. Change the street, unit, city, province or postal code and choose **Save site**. A blank site name is refused and your other changes stay on the page.
3. The crew's phone (Field Today) and its Directions link show the full corrected address the next time the page loads. A person already on the page sees the old address until it reloads.
4. A quote already sent keeps the address it was sent with. Office forms opened before the correction are refused, so reopen the call or quote.
5. The old address is not kept as a history.
6. You can only edit sites of the customer you opened. Another customer's site shows a not-found page, and a Field login is sent back to Field Today.

## When the crew changes after a correction

If a call is handed to a different Field person, the first person can no longer add time, a part or a photo, or press Done, even from a page they left open. The second person sees the corrected address. A resend from the old phone does not add a second entry, and pressing Done twice records one close-out. Check invoicing and payment separately.

## An order that has already been sent

A purchase order keeps the address it was sent with. It does not follow later changes to the job address.

1. If the job address has changed since the order was sent, Purchasing → the project's requests shows a notice with both addresses on an order that is placed, confirmed or has a problem reported. Nothing is sent to the supplier by the notice.
2. Contact the supplier directly to arrange a correction. If you need a replacement order, cancel the original with a reason the supplier can see.
3. If you cancel as the supplier confirms, reports a problem or marks delivery, only the first change saves. If you save first, the order stays Cancelled. If the supplier saves first, their update stands. Refresh and check for Cancelled before placing a replacement.
4. Once cancellation is confirmed, withdraw the request and send a fresh request. Record and approve the new supplier quote. Check the delivery address, then place and sign the replacement once. The supplier sees each order with its own address.
5. The notice goes away once the order is cancelled or delivered.
6. There is no way to change the address on an order already sent. That is deliberate for now.
7. Orders for service calls are not on a screen yet, so there is no notice for them.

## Pressing twice, two tabs, an old page

- A second press on Sign and send, Cancel, Confirm Delivery or Done does the action once.
- Two people saving the same site, project location or commercial context: changes to different fields are both kept. If both changed the same field, the second save is refused, nothing is lost, and the page reopens with the current values to try again.
- A commercial context saved with nothing changed makes no new version and says so.
- A page opened before something else changed says so and changes nothing. Reload and check what was saved before trying again.

## What PILOT can and cannot do

PILOT provides read-only lookups and training guidance.
- It finds service calls, quick quotes, invoices and projects by number or customer name, and answers how-to questions from the Training Centre lessons.
- It cannot look up purchase orders, suppliers or customer sites, so it will not show an order's address or the notice above. Use Purchasing and Contacts and sites.
- It never changes, sends or adds anything.
- It refuses wages, rates, costs, margins, profit and payroll. The only money it shows is an invoice's own total, paid and balance.
- A Field login gets only its own calls for today and Field how-to help.
- A supplier login, a person with more than one active company, or a revoked or inactive person gets no records.
- Its how-to answer gives a lesson's first five steps. The "if it goes wrong" notes live in the Training Centre lesson itself.

Pinned by: `test_v2_service_address_to_crew.py`, `test_v2_site_correction_during_reassignment.py`, `test_v2_purchase_order_address_after_site_change.py`, `test_v2_purchase_order_replacement_after_address_change.py`, `test_v2_purchase_order_answer_races.py`, `test_v2_stale_edits.py`, `test_v2_pilot_reads.py`.
