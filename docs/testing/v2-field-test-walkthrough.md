# V2 field test: repeatable Office and Field walkthrough (synthetic only)

Nothing here touches a hosted database, sends email, or spends money. Email is CAPTURED ("Captured, not sent").

## Start fresh (Mac Terminal, from the repository folder)

    python scripts/v2_field_test_seed.py /tmp/v2-field-test.db

The script refuses a file that already exists. To start again:

    python scripts/v2_field_test_seed.py --reset /tmp/v2-field-test.db

`--reset` removes the file ONLY if all of these hold: it carries this script's own marker (database id and marker row, never an
email alone), exactly one company, exactly the two seeded sign-ins, only synthetic customer addresses, no email that was really
sent, no unsaved write-ahead data, nobody else has it open, it is not a link and not inside the app folders. Otherwise it says
which check failed and removes nothing. Stop the server before resetting.

Run the app on the seeded file with `python scripts/v2_field_test_seed.py --serve /tmp/v2-field-test-2.db` (a new name), then open the entry points it prints.

## Walkthrough (office on a computer, technician on a phone-sized window)

1. Office `/service/quotes`: QQ-0001 is sent; open the customer link in a phone-sized window; Accept with a typed name.
2. Technician `/field/today` (phone): the call shows with Call and Directions. Add time, a part, a photo. Each shows under the call as
   "Waiting for the office". Press "Work done"; the call moves to "Waiting for the customer".
3. Office `/service/<call>`: choose Time and materials; approve each entry (a part needs what you charge); record the customer's confirmation.
4. Invoice at a deliberately WRONG rate. Record a payment.
5. Billing correction: Void is refused while a payment stands ("Reverse the payments first"). Reverse the payment with a reason, void the
   invoice with a reason, make a new invoice at the right rate (a NEW number; the voided one stays on the record), record payment in full.
   A payment larger than the balance is refused. Press Close out.
6. Closeout and warranty: `/projects/1/warranty` (the seeded job is closed): Email the handover (captured), then
   `/projects/warranties/expiring` and press Remind (once per warranty; pressing again says "already reminded").
7. Construction billing correction: on an accepted proposal, Make an invoice (deposit %), void it with a reason, make it again; both stay in the list.
   Pressing "Make the invoice" twice quickly gives ONE invoice and says it was already made.
8. Start again with `--reset`.

The same steps run automatically: `tests/test_v2_field_walkthrough_from_seed.py`, `tests/test_v2_deposit_invoice_post_to_list.py`,
`tests/test_v2_field_seed_reset_guard.py`. Not checked here: a real phone, a real browser, a real email.
