# V2 field test: repeatable Office and Field walkthrough (synthetic only)

Nothing here touches a hosted database, sends email, or spends money. Email is CAPTURED ("Captured, not sent").

## First company walkthrough · Office and phone

Use an isolated training database that supports company creation and separate browser sessions for the platform administrator, company administrator and worker. The two-user seed below is a separate exercise. Use fictional names, local message capture and a fresh database for this walkthrough.

1. In **Create a company**, select the **Main trade** before entering the company details. For a second run, expand **Additional trades (optional)** and choose one other trade. Check that the main trade stays selected. Create the company once.
2. Open the one-time invitation in the company administrator’s browser. Choose a password, then sign in. A second attempt to use the invitation must fail. Keep the invitation out of reports and screenshots.
3. Open **Getting started** and compare the company name and trades with step 1. Check the same details on a phone. If anything differs, stop and have the platform administrator check the company before entering work.
4. Open the Admin gear. Under **Pricing and documents**, select **How we price**. Check the current company default. In the training company, select **New pricing draft**. Use **0.20** for the target gross margin and **13** for tax in this Ontario example. Choose **Create draft**. Check that the policy shows a 20% gross margin and 13% tax before choosing **Approve pricing policy**, then **Use for this company**. Confirm the company default. These figures belong to this exercise only.
5. Save a fictional customer and site. Under **Start your first job**, choose **Log a service call**, **Quote a small job** or **Open projects**. Verify the customer and site before saving. Separately, open **Set Up This Project**, choose a new customer and omit the name once. Check that validation keeps the other entries and the Create button remains in view on a 1280 × 800 laptop.
6. Invite a Field worker using the capture inbox. Assign work and compare the assignment on the worker’s phone. Send time from Field and approve it in Office. Check that Field cannot view internal pricing. An ordinary Office member can view the crew register but cannot create a crew.
7. Expand a day, choose **Mark done** for a manual practice step, reload and choose **Undo**. Confirm the count returns to its earlier value. To correct an automatically tracked step, choose **Go there** and correct the source record. Sign back in and confirm that the first unfinished step is available.

Record elapsed time, device, outcome and any help required. A manually checked service step does not prove that a technician completed a call. Use the separate service walkthrough for that result. If a submission is interrupted, check for an existing record before trying again.

## Start fresh (Mac Terminal, from the repository folder)

    python scripts/v2_field_test_seed.py /tmp/v2-field-test.db

The script refuses a file that already exists. To start again:

    python scripts/v2_field_test_seed.py --reset /tmp/v2-field-test.db

`--reset` removes the file ONLY if all of these hold: it carries this script's own marker (database id and marker row, never an
email alone), exactly one company, exactly the two seeded sign-ins, only synthetic customer addresses, no email that was really
sent, no unsaved write-ahead data, nobody else has it open, it is not a link and not inside the app folders. Otherwise it says
which check failed and removes nothing. Stop the server before resetting.

Run the app on the seeded file with `python scripts/v2_field_test_seed.py --serve /tmp/v2-field-test-2.db` (a new name), then open the entry points it prints.

## Who signs in where (fieldseed53)

The seeded technician is a FIELD_ONLY member (the existing restriction, set through `set_field_only` by the seeded owner), exactly like a real
crew login. After the password sign-in the Training Centre page sends it to `/field/today`. From there it can add time, a part and a photo and
press Work done. Every Office page (`/service`, `/service/quotes`, a call's page, invoices, costs, projects, settings) sends a GET back to
`/field/today` and refuses a POST. The Office sign-in lands on the Training Centre as before; from there open `/service` or any entry point
that the script prints. If you want to see a screen as the technician, sign in as the technician in a separate browser profile or window,
not the same one as Office (one browser keeps one session). `tests/test_v2_fieldseed53.py` pins this with real sign-ins.

### Exact entry steps without typing an address (fieldpath55)

1. Technician (phone-sized window, own browser profile): sign in at `/login` with the technician login. It opens the Training page.
   First time it shows "Start my Field Crew training" and, beside it, **Open Field** (new). Press Start, then on the next page press
   **Open Field**. That is `/field/today`: the call, then Add time, Add a part, Add a photo, Work done.
2. If the phone loses its session mid-job, the press is turned away to sign-in and nothing is recorded. Sign in again, reopen Field,
   press the same form again: it records once (the form carries its own press id).
3. Office (computer): sign in with the Office login. On the Training page press **Open the Office** (new; shown on the first page and,
   after registering as the contractor, on My training). That is Home.
4. On Home choose **Service calls** in the sidebar. Expand its menu for **Quick quotes**.
   From a call use All calls or a status link. The project page also offers
   New Change Order, All change orders, Make an invoice, Close, Warranties, Final walkthrough invite and the Punch list form.
`tests/test_v2_fieldseed53.py` pins steps 1 to 3 and the project-page links, with the technician turned back from each Office link.

## Walkthrough (office on a computer, technician on a phone-sized window)

1. Office `/service/quotes`: QQ-0001 is sent; open the customer link in a phone-sized window; Accept with a typed name.
2. Technician `/field/today` (phone): the call shows with Call and Directions. Add time, a part, a photo. Each shows under the call as
   "Waiting for the office". Press "Work done"; the call moves to "Waiting for the customer".
3. Office `/service/<call>`: choose Time and materials; approve each entry (a part needs what you charge); record the customer's confirmation.
4. Invoice at a deliberately WRONG rate. Record a payment.
5. Billing correction: Void is refused while a payment stands ("Reverse the payments first"). Type the reason in the Why box, press Reverse on the payment, void the
   invoice with a reason, make a new invoice at the right rate (a NEW number; the voided one stays on the record), record payment in full.
   A payment larger than the balance is refused. Press Close out.
6. Closeout and warranty: `/projects/1/warranty` (the seeded job is closed): Email the handover (captured), then
   `/projects/warranties/expiring` and press Remind (once per warranty; pressing again says "already reminded").
7. Construction billing correction: on an accepted proposal, Make an invoice (deposit %), void it with a reason, make it again; both stay in the list.
   Pressing "Make the invoice" twice quickly gives ONE invoice and says it was already made.
8. Start again with `--reset`.

## The four-trade week on the same seed (SCN-H, synthetic)

The seed also enables electrical, plumbing, general contractor and steel in the one company and adds a plumbing walk-in call, a GC
job with an accepted proposal, and a steel job on its own customer. Expected money:

| Trade | Where | Expected |
|---|---|---|
| Electrical | `/service/quotes` QQ-0001 (customer accepts on the link, Office presses Convert, technician Starts, enters time, Work done) | 2 x 75.00 + 300.00 = 450.00, HST 13% = 58.50, invoice 508.50; pay 200.00 then 308.50 |
| Plumbing | `/service/<walk-in>` (Office dispatches to the technician for today) | flat 400.00 + HST = 452.00; a first payment of 452.00 reversed ("Cheque was for 425"), 425.00 entered; 27.00 still owing, so Close out asks to accept the balance |
| GC | `/accounting/projects/<job>/invoices/new` | 30% deposit = 3,988.23; Make the invoice pressed twice is one invoice; an identical payment entered twice is stopped as a twin; a wrong 1,000.00 is reversed and 988.23 entered |
| Steel | `/projects/<job>` | no invoice, no service money; the service calls made no project |

Retries that are safe: Convert twice (one call), Make invoice twice (one invoice), the same payment token twice (one payment),
reversing a reversed payment (nothing changes). The phone lists TODAY's calls only: a call dispatched for tomorrow appears tomorrow.
The phone shows Start this job first; time, parts and photos appear only once the job is started.

### An imported customer, quoted and worked without retyping

Office `/settings/data/` (or the link on Customers): import a customer CSV (preview, tick to confirm). The customer's address becomes its
service address ("Main address") and its email or phone its contact, so `/service/quotes/new` already offers them. Save the quote,
Send (captured), the customer accepts on the link, Convert to one call, dispatch, then as above. Expected for 2 x 50.00 + 100.00 at 13%: 226.00.
A customer imported with no address has no service address; the quote screen says to add one first.

Automated: `tests/test_v2_field_week_from_seed.py` (each test builds and removes its own seed file).

The same steps run automatically: `tests/test_v2_field_walkthrough_from_seed.py`, `tests/test_v2_deposit_invoice_post_to_list.py`,
`tests/test_v2_field_seed_reset_guard.py`. Not checked here: a real phone, a real browser, a real email.

## Backup and restore drill (local, synthetic only)

Proves a consistent backup and a restore of the synthetic seed match the source. It writes only new files in a folder you give it,
never overwrites, and refuses any database that is not the marked synthetic seed.

    python scripts/v2_field_test_seed.py /tmp/v2-field-test.db
    mkdir -p /tmp/v2-drill
    python scripts/v2_backup_restore_drill.py /tmp/v2-field-test.db /tmp/v2-drill

It prints the table and row counts and `PASS` only if integrity, foreign keys, row counts and a content hash all match. This is the
local part of Scenario G; the hosted backup age, restore on managed Postgres, disk headroom and alerts remain Outstanding.

## Field49 addition: quote to one job when the technician is already booked (synthetic)

The seed's technician already has a call in progress. On `/service/quotes/<quote>` (after the customer accepts) choose the technician
and the SAME time as that call. "Make the call" is refused with "already booked near then" and makes nothing; the quote stays
Accepted. Tick "Allow a double booking at this time" and press again: exactly one call is made, and pressing once more says
"Nothing was made twice". (Before this change the quote page had no way to confirm a double-booking.)

Repeatable launch, from the repository folder (Mac Terminal):

    python scripts/v2_field_test_seed.py /tmp/v2-field-test.db
    python -m pytest tests/test_v2_field_quote_convert.py tests/test_v2_field_week_from_seed.py tests/test_v2_field_walkthrough_from_seed.py -q

Limits: this was run with the Flask test client only. No real phone, browser, email or printer was used. The phone list shows today's
calls only. The seeded technician's call is booked "now", so any test that dispatches that technician near the current time needs the
confirmation tick (the week test now sends it).

## Access50 notes (second company, role switch, revocation; synthetic)

`tests/test_v2_access50.py` (second company built by the existing provisioning helper) pins: a field-only technician's phone page carries no
wage, cost or margin words and the Office service pages, photo, invoice and quote PDFs are closed to them; another company's calls,
photos and PDFs are closed to every sign-in in this company and a cross-company time entry writes nothing; switching Field only off
and on takes effect on the very next request in an open session; a deactivated technician's open session cannot record time, a part or
"Work done" and nothing is written. Backup and restore drill on a fresh seed (`scripts/v2_backup_restore_drill.py`): PASS.

## Office navigation and PILOT

Sign in to the new training seed as Office. From Training, open the Office and choose Service calls in the sidebar.
Expand the service menu to open Quick quotes. Use the chat icon in the header to open PILOT.

1. Select **Show service calls**. Compare the results with Service calls and open one linked record.
2. Ask **List quick quotes**. Reload the page, choose **History** and reopen the conversation. Both answers should appear.
3. Choose **New chat** and ask **How do I invite my people?**. Check that the instructions match the Office workflow.
4. Sign in as the technician in a separate browser session. Open Field from Training. Office chat and its history must remain inaccessible.

PILOT saves conversations in the synthetic database. It looks up each question separately and makes no paid calls.

## Contract job: change order to closeout (contract57)

On the seed's contract job (`gc_project_id`), by the Office forms only: New Change Order (from the project page), add a priced line, set
Approved, then Make an invoice (the approved order is offered; a draft or unpriced one is not), Mark as sent, record the payment, add a punch
item against the change order, Close (refused until the open item is confirmed), close again (no second record), Reopen. The change-order
invoice is 1,200.00 + 13% HST = 1,356.00; invoices, paid and balance are identical before close and after reopen.
`tests/test_v2_contract57.py` pins it, with the technician turned back from each Office action. No defect was found; no app change.

## Change order credits and extra work (credit58)

Checked on the synthetic seed's contract job, by the Office screens' own forms (`tests/test_v2_credit58.py`):

- A line typed as **Credit (−)** is signed negative. A credit-only order of 500.00 is -500.00, HST -65.00, total -565.00, and it can be approved.
- A mixed order (charge 900.00, credit 300.00) is 600.00 + 78.00 HST = 678.00 and is invoiced once, as `CHANGE_ORDER`, with the same figures.
- **Gap found and fixed:** an approved order that nets to a credit or to nothing was offered on *Invoice from an approved change order* and then refused with "The amount must be more than zero." Now such an order is not offered. The invoice page lists it under "Approved change orders with nothing to invoice" (credit of $X before HST, linked to the order), and a posted attempt says "Change order CO-… is a credit of $X before HST, so there is nothing to invoice on it. Nothing was made." No invoice is made.
- Extra work reported by the Field-only technician (job confirmed first, repeat of the same press makes one report) reaches the Office review page's "Estimate it and prepare the change order" link. The technician cannot open the pricing form. Approving extra work asks for the internal direct cost first (by design); without it the order stays a draft and is not offered. With it, the order is invoiced once.

Not decided here (Codex / Joel): an approved credit order is not applied to any invoice. The final invoice on a proposal is what is left of the proposal only. How a credit should reach the customer (a credit note, or a lower final invoice) is a product decision, so nothing was built for it.

## Net credits through final billing, profit and closeout; A/B retries (net59)

Checked on the synthetic seed's contract job and call, by the screens' own forms (`tests/test_v2_net59.py`).

- **Gap found and fixed:** an approved credit change order (credit58 stopped it being offered as a bill) was ignored by the proposal's own invoices, so the final invoice billed the full original contract. Now the credits come off what is left to invoice on the accepted proposal (before HST), and their HST comes off the HST: on the seed, a 30% deposit (3,529.41 + 458.82), then a 500.00 credit (-65.00 HST), gives a final invoice of 7,735.30 + 1,005.59 = 8,740.89. The invoices add up to 11,264.71 + 1,464.41 = 12,729.12. The final invoice's description names the credit ("…, less approved credit CO-… ($500.00 before HST)").
- Percent steps, the payment schedule page ("Contract before HST") and the "more than is left to invoice" limit all work from the contract after credits. A credit approved after a deposit is not retro-fitted to the deposit; the final invoice takes it. Once the contract is fully billed, nothing more can be billed, and a Final press with nothing left says "Nothing is left to invoice on this proposal. Nothing was made." A second press of Final within 30 seconds returns the invoice the first one made.
- Credits are applied only when the project has exactly one accepted proposal. With several, which proposal a credit belongs to is not guessed, so none is applied silently (not exercised here).
- Paid in full, closed, reopened: every invoice figure and status is the same before and after. The credit order itself is never made into an invoice.
- Profit view: the job's authorized revenue (monitor) was already counting a credit order as negative revenue (-300.00 credit plus a 100.00 + 10.00 markup order gives -190.00 against a 2,000.00 baseline, so 1,810.00); the margin is measured on that. A credit stores no cost reduction (cost is only stored for extra work), so the budget is unchanged. That is existing behaviour and was not changed.
- A/B retries: the customer's quote link pressed twice shows "already been answered, Accepted by …"; an Office accept from a stale page is refused and changes nothing; convert twice makes one call; the phone's hours (same token) and Work done sent twice make one time entry; customer approval twice, invoice twice, void twice (served form), and the invoice made again once; the payment retried with its token counts once; closeout twice closes once.

## Credits after billing, several proposals, and isolation (credit60)

Checked on the synthetic seed (`tests/test_v2_credit60.py`).

- **Several accepted proposals:** which proposal an approved credit lowers is not guessed. A Final invoice with no amount is refused ("approved credit of $X before HST and more than one accepted proposal… Enter the amount to invoice… Nothing was made."). Any amount is checked against each proposal as before and also against all the contracts together less the credit ("more than is left to invoice on this job after its approved credit ($Y before HST)"), so the job can never be billed more than it agreed.
- **Credit approved after billing or payment:** the invoice page shows "Invoiced more than the contract" (before HST) and nothing more can be billed. Closing the job is refused (400, the close page names the amount and offers a tick box "I know the job is invoiced more than its contract… close it anyway"). A ticked close is allowed, is the same on reopen, and changes no money.
- **Putting it right:** a paid invoice cannot be voided ("Reverse the payment first"). Reverse the payment, void the invoice (each pressed twice is one reversal and one void), make the Final again (pressed twice is one invoice): it is then worked out after the credit (11,264.71 + 1,464.41 = 12,729.12), pay it, and the job closes with no warning.
- **Second company:** with its own administrator signed in, none of the first company's project, credit order, invoice, payment, reversal, void or close/reopen pages or presses work (302, 403 or 404), nothing changed, and the sums that decide billing and closeout see nothing of the first company's project.
- Not exercised: a credit across several proposals after one is fully paid; the customer being refunded (no credit note or refund screen exists).

Test clock note (credit60): the seed books its own call at the moment it is built, and the Office will not double-book a technician within two hours of another call. The shared test helper `_today_at` (tests/test_v2_field_week_from_seed.py) typed fixed times such as 11:00, so 36 service tests failed whenever they ran between about 09:00 and 13:00. The helper now moves a typed time that falls inside that window to the nearest time today outside it, so the same tests pass at any hour. No app code changed for this.

## Different HST rates, a fully paid proposal, negative HST, and field-week reset (tax61)

Checked on the synthetic seed (`tests/test_v2_tax61.py`, `tests/test_v2_reset61.py`).

- **Gap found and fixed:** a credit's HST can be bigger than the HST left on the invoice that carries it (a 25% credit against a 13% job, or a small last proposal at 5%). The old code worked out a negative HST and the database refused the invoice with a raw check error. Now the invoice is refused in plain words ("The approved credit's HST is more than the HST left to invoice, so this invoice would show negative HST. Nothing was made. Void and remake an earlier invoice so the credit comes off it, or ask the office to check the HST rate on the credit."). Nothing is made; voiding and remaking an earlier invoice, or billing the whole room in one invoice, puts it right.
- **Two proposals, 13% and 5%:** the first is billed in full and paid; a Final with no amount is still refused while a credit exists; a part at 5% is rounded to the cent; void and reissue gives the same figures; a double press makes one invoice; the invoice that uses up the job's room carries the HST that is left (proposal HST plus the credit's HST less the HST already invoiced), so the invoices add up to the contracts less the credit, and the HST to the HST less the credit's HST, to the cent.
- **Field-week reset:** a seed file the Office has used (a credit, a final invoice, a payment, a closed job) is still resettable; a leftover write-ahead file refuses the reset and removes nothing; once cleared the reset removes the file, a reset of a missing file is refused plainly, and the rebuild gives exactly the first build (same counts, call and quote numbers) with none of the old invoices or credits. Building onto an existing path is refused and leaves it byte-for-byte. A file that now holds a second company is refused for reset and left alone.
- The four trades' retry behaviour (one call per quote, one time entry per token, one invoice, one payment, one close) is already covered by `test_v2_field_four_trades_dispatch_to_reconciliation.py`, which is part of the regression below.
- Not exercised: PostgreSQL row locks; a real browser or phone; a refund or credit-note screen (none exists).

## Estimate decision to approval, mixed profit, roles, stale version; custom reminders (review62)

Checked on synthetic data (`tests/test_v2_review62.py`).

- **Mixed embedded and added profit, traced end to end:** labour 100 h at $80 = 8,000.00 (no profit layered on); material 10 x 200 = 2,000.00 at the 15% margin = 2,352.94 (profit EMBEDDED in the price, 352.94); equipment 3,000.00 with a 10% company markup = 3,300.00 (profit ADDED, 300.00). Estimate 13,652.94 before HST (direct 13,000.00, gross profit 652.94), HST 1,774.88, total 15,427.82. The P&L's revenue, materials-with-margin and the equipment package, the frozen approval summary and, after the reviewer approves, the proposal (13,652.94 + 1,774.88 = 15,427.82) all say the same. The P&L withholds crew profit and cost rather than showing $0 when no crew cost is recorded.
- **Roles:** a field person is refused (403) and a signed-out visitor sent to sign in; an office member without the economics permission is told plainly and nothing is made. No request and no email in any of these. A reviewer who is not on the company's office team is refused.
- **Retries:** the send pressed twice is one request and one email ("already out for approval"); the approval pressed twice is one sign-off, one proposal and one alert per recipient; a send from a stale page after approval is refused ("already approved").
- **Gap found and fixed (stale version):** while an estimate was out for approval the office could still reopen a stage and add cost; the reviewer's approval of the OLD figures then signed off and locked the NEW ones, or failed silently and left the request waiting forever. Now, when the approval comes back, the figures the reviewer approved (the frozen P&L) are compared with the version as it is. If they differ, nothing is signed off, locked or built, no alert goes, and the request is set aside. The estimate page says "The estimate changed after it was sent, so that approval was not used" and offers Send again once pricing is finished.
- **Custom reminder time beside the automation:** a bad custom window (latest before start, or not a time) is refused plainly and changes nothing. With a custom 11:00 to 11:30 window the 15-minute cron sends nothing at 10:55, one reminder per person at 11:05, and nothing more at 11:05, 11:20 (twice) or 11:29, with one text for a person who chose texts. Moving the window later the same day sends nothing more that day; switching reminders off sends nothing.
- **Customer follow-up:** the unsigned change order reminder is off until an interval is set, then three sweeps (with the end of day reminders running beside them) send one email; a shorter interval does not send again straight away; an interval due together with an undelivered retry is still one send.
- Not exercised: real browser or phone; the PostgreSQL row locks; a real SMS provider; the weekly start-date reminder beside these (covered separately by test_start_date_confirmation).
- Stale test corrected (review62): `test_a_newer_approval_supersedes_an_older_one_for_the_same_material` failed on the base because a second press of the same decision on the same price is deliberately a no-op (it returns the first approval); the test now proves that, then approves a genuinely new price as the newer approval. No app change.

## Customer reminders: what exists, double press and automation (reminder63)

The combined build already includes the proposal reminder editor (fcffb797). This separate signing change covers Resend Invitation and its interaction with automatic unsigned change-order follow-up. It does not add another reminder schedule.

Checked on the synthetic change-order signing request (`tests/test_v2_reminder63.py`):

- **Gap found and fixed:** Resend Invitation pressed twice emailed the customer twice (two mails, two audit events). Now a second press within 30 seconds sends nothing and says "The invitation was just sent again, so nothing more was sent. The customer has one new email." A real resend later (past 30 seconds) sends again.
- **Automatic reminder and a manual press:** a manual Resend straight after the automatic reminder, or the sweeper straight after a manual Resend, is still one email.
- "Get link to copy or text" sends no email and does not block a real resend.
- A voided request cannot be reminded by hand or automatically; nothing is sent.
- Not exercised: a real browser or phone; real mail delivery (captured only).

## trades64 (second company, four trades, payment and profit, retries, denials, reset and recovery)

Synthetic only, local only. `tests/test_v2_trades64.py` (3 tests):

1. Company B runs Plumbing, Electrical, HVAC and Carpentry quotes through the screens: sent, refused conversion before acceptance, accepted, converted (three presses give one call), started, hours (double tap gives one entry), done, review approved twice, customer approval, invoice twice (one live invoice at the quote's subtotal, tax and total), half payment twice, wrong payment reversed twice, paid again twice, closeout twice. Profit per call and in total uses each approved cost once. The field phone and the first company's office are refused on the money screens and move nothing. A SQLite backup of the finished state has an ok integrity check, paid equals billed, four reversed payments and four completed calls.
2. A used four-trade seed (credit, final invoice, sent, paid, project closed) is backed up with the restore drill, the source fingerprint is unchanged, the restored copy matches, a second drill into the same folder refuses to overwrite, then reset and rebuild gives a clean seed.
3. A time-and-materials call (hours at the hourly rate plus costed parts): an invoice before approval is refused and makes nothing; double taps give one hours entry and one part entry; one invoice; one payment; profit counts labour and parts once each.

No app defect was found; no app code changed. Status: Ready for Independent Verification.

## pricing65 (V2-034 flat-rate menu, V2-035 time and materials, V2-082 invoicing a Field call)

Gap found: nothing let a company quote from its own price list. Quote lines were typed free text. Fix, with no migration: the company's pricebook (cost items; Service items listed first) is the flat-rate menu on the quote New and Edit screens. A menu pick fills a blank description and a blank price (cost plus markup, to the cent); typed values win; an item that is not in this company's pricebook is refused and saves nothing. The menu shows price, internal cost and margin to the office only. The Field has no quote screen (refused, nothing saved), and another company's pricebook never appears.

Already covered and re-checked, no change: T&M hours plus costed parts invoice once at the hourly rate (test_v2_service_job_end_to_end, trades64); Field done leads to office review, customer approval and one invoice (trades64); the Field cannot open the invoice or the money.

Not built: the quote line stores no pricebook link or frozen cost (that needs a column, so a migration), so margin is shown at pick time and the finished call's actual margin comes from the call's profit.

`tests/test_v2_pricing65.py`, 3 tests. Status: Ready for Independent Verification.

Stale test corrected (no app change): `test_a_field_only_user_and_another_company_cannot_restore_or_remove` added a field-only grant the seed's tech already has, so it failed on a duplicate grant before and after this patch. It now adds the grant only if missing.

## book66 (V2-033 trade pricebooks, V2-083 service receivables and payment reminders)

Checked first: project invoices already have receivables aging and holdback (customer_payments.aging). Service-call invoices had none, and there was no trade-seeded pricebook. Closed with no migration:

- V2-033: `app/services/trade_pricebooks.py` holds a starter price list per trade (electrical, plumbing, HVAC, painting, framing) as ordinary cost-item rows. It only adds codes the company does not have, so a company's own re-priced or switched-off item is never touched, pressing it twice adds nothing, and rows belong to one company. It installs only for trades the company has enabled. Office button "Add starter prices for my trades" on the quote screen (POST /service/pricebook/starter). The rows are the quote menu from pricing65.
- V2-083: `app/services/service_receivables.py` and `/service/receivables`. A service invoice is due 30 days after it is issued (the project-invoice terms; there is no due-date column). Aging buckets reuse the project buckets. Owing is total less payments received, so a reversed payment is owing again; paid and void invoices are not listed; one company only.
- Reminder: one email through the existing pipeline (captured locally or held by the allow-list), template SERVICE_INVOICE with a reminder wording, related_type SERVICE_INVOICE_REMINDER. Refused if one went out in the last 7 days (double press, or office and automatic run meeting); a FAILED reminder is retried. Refused for a paid or void invoice or one with no email. The automatic run is OFF unless SERVICE_INVOICE_REMINDER_DAYS is set; it has no scheduler hook yet (call `run_automatic`), so no existing automation changed.

Existing behaviour noticed, not changed: enabling a trade again on the same day it was disabled hits the unique (company, trade, start date) rule.

`tests/test_v2_book66.py`, 6 tests. Status: Ready for Independent Verification.

## repeat67 (V2-060 recurring maintenance, V2-085 recurring invoice and holdback)

Checked first: no recurring plan existed anywhere. Project-invoice holdbacks already exist and are tested (customer_payments, test_v2_m2a_customer_payments); service calls have no holdback and need none. No migration.

- Plans (`app/services/maintenance_plans.py`, `/service/maintenance`, office only): customer, service address, work, flat price per visit, every 1/2/3/6/12 months, first visit, optional technician. A plan is one company setting row, so it belongs to one company. Saving twice from one form saves one plan.
- "Make calls that are due" (or `generate_due`): one ordinary FLAT_RATE service call per due plan, dispatched to the technician at 09:00 on the due date when one is named. The call's unique token is plan + due date, so a second run, two tabs, or a crash after the call but before the plan was updated can never make a second call for that date. A plan that was behind makes ONE call, moves to the next future date and records how many earlier dates it skipped.
- Pause, resume, end (ended cannot restart) and Change (price, spacing, wording; later visits only; visits already made keep their price). Each carries what the page showed, so a stale page changes nothing.
- Field: the technician sees the generated visit on Today and runs it like any call (start, hours, done); the phone never sees the price or the plan screens.
- Recurring invoice: each visit is invoiced once at the flat price with HST by the existing flow (450.00 + 58.50 = 508.50 in the test); the next year's visit is a separate call and invoice. A periodic fee with no visit is not built.

Not run: a real browser. The Playwright end-to-end files cannot run in this workspace (the browser runtime is not installed and nothing may be installed), so the screens are tested through the Flask test client only.

`tests/test_v2_repeat67.py`, 6 tests. Status: Ready for Independent Verification (first milestone; regression follows).

## release68 (V2-085 holdback release)

Browser UAT found a milestone invoice (50 percent step: subtotal 5882.36, 10 percent held 588.24, paid 6058.83, due now 0.00) with no way to release the held amount. Now the Office releases it on the same invoice, on purpose, with no schema change and no automatic billing.

- Invoice screen: a Holdback panel on a sent invoice that has a holdback. "Release holdback" (optional note) makes the held amount due now; the invoice then shows "Holdback released ... by <name> on <date>" and "Undo release" (needs a reason). Nothing releases by itself and no payment or invoice is made by the release.
- State is the invoice's own audit history: "holdback released" and "holdback release undone" events; the newest one decides. due_now and the receivables aging read it, so a released amount owes and ages (588.24 in the 1-30 or 31-60 bucket) with the rest of that same invoice, and an undone one stops owing.
- A second press finds it already released and does nothing (one history entry). A form that showed a different held amount, or an invoice whose payments changed since the page was drawn, releases nothing. Draft, paid, void and no-holdback invoices are refused. Another company gets "Not found". A field-only user is sent back to the Field and releases nothing.

`tests/test_v2_release68.py`, 4 tests. Status: Ready for Independent Verification.

## close69: deficiencies on a service call (V2-064) and company scope (V2-062)

Synthetic only. On a call that is under way, the technician (Field, Today) or the office (Service call page) notes anything still to put right. The technician can mark their own item Fixed. Only the Office can leave one as it is, and it needs a reason. A double tap changes nothing. An open item blocks closing out the call until it is fixed or left with a reason. A closed call, another technician, another call or another company is refused. No schema change: each item is a history event on the call.

## guide70 (V2-105 FC-028: lessons match the real controls)

Checked first: c18 (Office) and f10 (Field) taught quotes, service calls, warranty and handover, but nothing for deficiencies, holdback release and undo, or a four-trade company's first day. Added with no schema change:

- c18-deficiencies (Office): Note it, Mark fixed, Leave as it is (reason required), and Close out refusing while one is open.
- c18-holdback-release (Office): Accounting, Invoices, the invoice, Holdback panel: Release holdback, Undo release (reason required).
- c18-day-one-trades (Office): Add starter prices for my trades, quote from the menu, Maintenance plans (Make calls that are due), Service receivables (Send reminder).
- f10-deficiencies (Field): Note it, Fixed, Work done. No money wording.
- Warranty and handover (Email the handover, Log a callback) were already taught; the test now ties their wording to the real page.
- Workflow map and UAT cases list each new lesson. tests/test_v2_guide70.py fails if a button named in a lesson is renamed or removed on the page.

## start71 (V2-102 / V2-105: first day for a new multi-trade company)

Checked first: the Getting started checklist covered construction, but a service company had no step for its trades' starter prices or for its first assigned service call. Added with no schema change:

- Day 1 step "Trades and starter prices (service companies)": Service, Quick quotes, New quote, Add starter prices for my trades. It ticks itself once the company has a service price list. A construction-only company ticks Mark done.
- Day 3 step "Send a first service call to a technician": ticks itself when a call is assigned. It points to Contractor module 18.
- Both steps link to real pages. They are per company: another company's progress is untouched. A field-only person cannot open the checklist or tick a step.
- tests/test_v2_start71.py (2 tests). test_getting_started.py now counts 18 steps.

## steps72 (V2-105 sequential use of the Field module 10 exercises)

Checked first: both f10 exercises (and the c18 service-call exercise) named SC-0001, and the first one finishes it, so the deficiencies exercise had nothing left to work on. The seed already has SC-0002 (Burst pipe, no one assigned).

- Run in this order on the seeded clinic: f10-service-call on SC-0001 (already started: add hours and a part, Work done), then c18-service-call (approve, invoice, pay, close out SC-0001), then c18-deficiencies (Office assigns SC-0002 to Synthetic Tech), then f10-deficiencies (start SC-0002, Note it, Fixed, Work done), then the Office closes SC-0002 out.
- The lessons now say which call each exercise uses and that SC-0001 is finished. The Office lesson gained a dispatch step.
- tests/test_v2_steps72.py (2 tests): the wording, and the whole sequence through the screens' own POSTs, including the close-out being held until the deficiency is fixed.

## return73 (section 6 field correction: reject after Work done, send back, retry)

Mobile UAT finding: a valid photo shows Approved at once, while time and parts wait for the office. The f10 and c18 lessons now say so.

Gap checked and closed (no schema change): after Work done the office could reject an entry with a reason, but the call stayed waiting for the customer, so the technician could not add the corrected entry. New Office control on an awaiting call: "Send back to technician" (reason required, POST /service/<id>/send-back), recorded as a "sent back" event. The phone shows "The office sent this back: reason" and the old entry as Sent back with the office's reason. The technician adds the corrected entry (a double tap is one entry) and presses Work done again. Rejected entries bill nothing, so the invoice is built from approved entries only. A second press changes nothing. It is refused once the customer has confirmed, and an invoiced entry cannot be rejected. tests/test_v2_return73.py (3 tests).

## cycle74 (stale tabs around the correction cycle)

Gap checked and closed (no schema change): after the technician corrected and pressed Work done a second time, an old Office tab could still send the call back or confirm the revised work, and an old phone tab could press Work done again. Each call now has a cycle number (every "work done" and every "sent back" event counts once). The Office confirm and Send back forms, and the technician's Work done form, carry the number they were served at. A form from an earlier cycle is refused with "This call changed after you opened this page… Reload the call, check the work, and do it again on purpose" and changes nothing. The same page pressed twice stays safe (one send back, one work done, one confirmation). A direct post that carries no number is not judged. tests/test_v2_cycle74.py (3 tests).

## entry75 (stale Field entry pages and stale hand-over pages)

Gaps checked and closed (no schema change):

- An old Add time, Add part or Add photo page pressed again for an entry that the office sent back (or the technician took back) used to answer "Saved." while nothing was on the call. It now says the entry was sent back or taken back and to enter it again; nothing is added and nothing bills. A fresh page is a new entry, and a double tap of a fresh page is one entry.
- Taking back the same entry twice (an old tab) is refused as before and records nothing more (one event). A taken-back entry still cannot be revived, an approved entry still cannot be taken back, and nothing can be added after Work done.
- A call handed to someone else counts as a change of cycle, so an old Hand over page, an old Work done page, and the Office confirm and Send back pages served before a hand-over (even one that returned to the first technician) are refused with "This call changed after you opened this page". The hours each person worked stay with that person.

tests/test_v2_entry75.py (3 tests).

## fresh76 (new entries and withdrawals need the current cycle)

Codex correction to entry75: a second phone tab left open before Work done could still add unreviewed time, parts or a photo, or take back the original time entry, after the office rejected a part and sent the call back. Closed (no schema change):

- The Add time, Add part, Add photo and Take back forms now carry the cycle they were served at. A form from an earlier cycle (work done, sent back or handed over since, including A to B to A) is refused. Nothing is saved, and the message repeats what was typed ("NOT SAVED: 5 h Extra ...") so it can be entered again; a photo says to take it again.
- Exact replay is unchanged: the same token pressed again returns the entry already saved (a sent-back one says so), with no second row.
- A fresh page works: corrected time, a part, a photo and Take back each go through, and a double tap of a fresh page is one entry. A direct post that carries no number is not judged.
- Billing in the test: 2 h x 75 plus the right part at 60 = 210.00 once; the wrong part and the stale extras never bill.

tests/test_v2_entry75.py now has 5 tests (the unused-old-form test is updated: that page is refused, a fresh one is the way in).

## wt3-tutor77: Training Centre return paths

- Every Training Centre "return to" value (the Tutor Minimize/Open control, the Workflow map Back button, the sign-in
  page, the supplier practice return) now goes through one local-path check, `practice._safe_training_path` and
  `practice.safe_training_return`. The Tutor control had redirected to whatever "back" it was sent.
- Kept: `/training`, `/training/lessons/<key>?step=2#step-3`, `/training/uat`.
- Refused, with the Training Centre home as the fallback: other hosts, `//host`, backslashes, schemes, control
  characters, `/trainingx` look-alikes, non-Training pages, over-long values.
- Check: sign in as a trainee, open a lesson at step 2, press Minimize on the Tutor. You come back to the same lesson
  step. Press Save and exit, then Continue where I left off: the same step. A contractor, office, Field and supplier
  trainee each see only their own pathway's lessons.

## wt3-archive78: Archive on the project (ported from b6442a37)

- Every project page, the Documents folder view (tree) and the folder zip carry an **Archive**, empty ones too.
- In it: documents archived by a person, earlier uploads kept under one document ("v1 - name.pdf"), and an older
  estimate, proposal, drawing, schedule or internal summary filed separately whose title carries a lower R, REV or v
  number than another with the same title (R8 once R9 is filed). Internal ones sit in Archive's own
  "INTERNAL - DO NOT SHARE" folder.
- Not archived: current versions, different options (Option 1 R8 is not Option 2 R8), change orders, purchase
  orders, invoices, signed contracts and other signed documents. Each is its own record whatever its number.
- Worked out when read. Nothing is moved, renamed or rewritten, no migration. Old versions open and download at their
  own links (`/documents/<id>/file?v=1`) with their exact bytes. Access is Documents' own: another company and
  field-only crew get nothing new.
- Check: file "Deck Estimate R8" then "Deck Estimate R9" on a project. The project page, the folder view and the zip
  show R8 under Archive and R9 in place.

## wt3-review79: estimate emailed for approval, then declined, voided or expired

- Email an estimate for approval. On the reviewer's phone tap Decline (or void the link in Signing, or let it run out).
  The estimate page no longer says "Waiting on ...". It says who declined (or that the link was voided or ran out),
  that nothing was approved or locked, and offers "Email ... for approval" again.
- A fresh review makes a new request and a new link. The old link stays closed, even in a tab that still has it open.
  The old request stays in the history. Only the new link can approve, and it approves once: one proposal, one alert
  to Ben and one to Joel.
- If the estimate was changed after it was sent, the existing "changed after it was sent" message is unchanged.
- A request that was already stuck on "Waiting" is repaired the next time the estimate is opened or a send is pressed.

## Month calendar keeps its month through load and resize (calendar80)

1. Open **Schedule**, choose **Month**, and open January 2027 (`/schedule?view=month&year=2027&month=1&day=5`).
2. The **January 2027** heading sits at the top and the first January week is directly under it.
3. Make the window taller or shorter, or turn a phone sideways and back. January stays directly under its heading.
4. Scroll with the wheel, the arrow or Page keys, or a finger swipe, then resize again. The week you were reading stays at the top. The page does not jump back to January.

Checked in real Chrome at 1024x835 to 1024x1080 and at phone size (390x844 and 844x390) by `tests/test_v2_calendar80.py`.

## Training Centre: the project Archive and the reviewer retry (Contractor module 19)

- **Older versions and the project Archive.** Open Training Centre, Contractor, module 19. The lesson takes you to Projects, the project, Project Documents, then the Archive group, then Download folder (zip).
- **When a reviewer declines, voids or lets the link run out.** The second lesson goes from Email (name) for approval, to Decline on the link, to the line on the estimate page, to a fresh review, to the old link signing nothing, to Sign & Accept once on the new link.
- The Office roles see both lessons. The crew does not.

## Withdraw a review request that is still waiting (withdraw82)

1. Email an estimate to the internal reviewer. The estimate page says **Waiting on (name) to approve**, with a box and **Withdraw review request**.
2. Type why and press **Withdraw review request**. The page returns to the estimate and says the approval link was voided and nothing was approved.
3. The old link signs nothing. **Email (name) for approval** is back; a fresh review can be sent and approved once.
4. **Review Pricing** shows the same **Withdraw review request** beside a summary that is awaiting the approver.
5. Someone who may not manage the approval (for example the crew) does not see the button and the request is refused.

## Estimate approval: withdrawn, declined, expired, or the price changed after sending (review83)

1. **Withdraw review request** (an authorized office member) ends a waiting review at once. It says the approval link was voided.
2. **A reviewer who declines** ends it too, and **a link that is not used runs out by itself**. Nobody presses anything.
3. If you **change the price after sending**, the old link is closed as soon as the change is seen, whether the office page or the reviewer's link is opened first. The page says the estimate changed and the approval was not used. The reviewer's Sign says nothing was signed.
4. Finish the pricing again, then **Email (name) for approval** sends a fresh review. Only the newest link can be approved, once, as one proposal built from the new figures.

## Service-call payments entered twice, and a quote converted after a retry (payment84, quote84)

1. On a service call, record a payment, then try the same payment again straight away. The page says **This exact payment was just recorded** and nothing is recorded. If the customer really paid twice, tick **This is a second, separate payment of the same amount**.
2. If a duplicate was recorded by mistake, type the reason in the **Why** box beside it, then press **Reverse**. The balance goes back up, the call is no longer Paid, and the history keeps both lines.
3. A quote becomes one service call however many times **Make the service call** is pressed, from two tabs, or after a fix and a retry. A call that was made but not finished the first time is finished by the retry, with its **from quote** line in the history.

## Change order billing across two tabs, close and reopen, and a service payment corrected in one tab (co85)

1. Invoice an approved change order, then press **Invoice the change order** again from a second tab straight away. You land on the same invoice ("already made a moment ago. Nothing was billed twice"). Minutes later the second tab says the change order is already invoiced.
2. Editing a billed change order from an old page is refused. Void the invoice (with a reason) and exactly one new invoice can be made. The voided one stays in the history.
3. Close the job, reopen it twice, close it twice: one invoice, and the history reads close, reopen, close.
4. On a service call, reverse a wrong payment and enter the corrected one in one tab. An old second tab cannot reverse the old row again or enter the payment a second time. Nothing changes.

## Interrupted training setup, and the four-trade guidance (setup87)

1. If `flask training build-environment` stops part way, it prints the people already made with their passwords and says to run the same command again. Running it again adds only what is missing: no second account, no second job, and the people already made keep the passwords that were printed.
2. A company's trades (plumbing, electrical, HVAC, carpentry) are chosen by the platform administrator when the company is set up. **Add starter prices for my trades** adds prices for those trades only. If it says to turn on a trade first, ask the platform administrator; the office cannot switch trades on.
3. Before pressing **Reverse** on a payment, type the reason in the **Why** box beside it. The button does nothing until Why is filled in.

## An invoice made, voided as an error, and an old page (void88)

1. Open **Make an invoice** in two tabs. In the first, invoice the change order (or a deposit or final), then void it with a reason.
2. In the second, old tab press **Invoice the change order** (or **Make the invoice**). It says the page is out of date and nothing was made. No new Draft appears.
3. Reload **Make an invoice** and press it again. That is the deliberate new invoice: exactly one, with the voided one kept in the history.
4. If the second tab pressed it moments after the first tab made the invoice, and before any void, it shows the same invoice and bills nothing twice. Minutes later it says the change order is already invoiced. Service call invoices are handled on their own screens and are not changed here.

## Roles and four trades (roles88)

1. The field crew login is refused (no page, nothing changed) on every service-call and accounting screen, GET and POST.
2. **Add starter prices for my trades** names the trades it added prices for. A second press says they are already there and adds nothing. A trade with no starter list (for example Steel and fabrication) is named and told to add its own prices under Costs → Cost library. A company with no trade set says the platform administrator has not set one. Carpentry is set up as the Framing trade.

## Field delivery counted once (receipt91)

1. On Field, Confirm Delivery shows **Still due**. Save Short with a note; the order stays open with the rest outstanding.
2. Press the same Short again from an old page: it says it is more than is still to come, and nothing is recorded. Press Received from an old page after everything was counted: it says everything was already counted on site, and nothing is recorded (no empty receipt).
3. When the rest arrives, count only what came. Each line ends at exactly what was ordered. Damaged pieces are never counted as arrived; the office closes a damaged delivery with a reason, and a second close says it is already resolved.
4. A delivery posts no cost by itself. Job cost changes only when the office enters it, once. The supplier login and another company cannot confirm a delivery.

## Saved estimate versus the pricing preview (preview92)

1. On an estimate with $10,000.00 of cost and nothing applied, set Target gross margin to 20 and press **Save and recalculate**. Project pricing shows a selling price of $12,500.00. Estimate Totals still shows the saved $10,000.00.
2. Under Estimate Totals a note now reads "Saved $10,000.00 before HST; preview $12,500.00", and says the saved figure is the cost with no profit yet, and that a 20% gross margin is a share of the price (cost ÷ (1 − 20%)), not a markup on cost. It says the saved figures change after you approve the costing and apply pricing.
3. After approving all costing and applying pricing, the two agree and the note goes away.
4. If the amounts differ for any other reason (a line that already carries its own profit, or a cost changed after approval), the note says only that the two figures are different and gives both. It does not guess a cause. "Working costs changed. Approve all costing again before applying pricing." still shows beside it.

## A site address corrected, and what the crew and the orders show (site371, address372, replace376)

Synthetic only. Each step is pinned by a test named at the end.

1. Customers → the customer → Contacts and sites → **Edit** beside a site. Change the street, unit, city, province or postal code and save. A blank site name is refused with the current values shown. Another customer's site gives a not-found page, and a Field-only person is sent away.
2. Open the same site in two tabs, change different fields in each and save both: both changes are kept. Change the same field to two values: the second save is refused, nothing is lost, and the page shows the current values with a fresh form.
3. The crew's phone (Field Today) and its Directions link show the full corrected address on the next load. This holds through Work done, the invoice and the payment, which are made once.
4. A quote already sent keeps the address it was sent with, and the office forms opened before the correction are refused. When the customer accepts, the new call shows the corrected address.
5. If the call is handed to a second Field person after the correction, the first person is refused (old page, new entry, Done) and the second sees the corrected address. A retry from the old phone gives one entry, and Done twice gives one close-out.
6. A project purchase order that was already sent keeps its sent address. Where the project's job address has since changed, Purchasing → the project's requests shows a notice with both addresses on a placed, confirmed or problem order. Nothing is sent to the supplier by the notice, and a delivered or cancelled order shows none.
7. To change what the supplier is told: cancel the order with a reason, verify that the order shows Cancelled, withdraw the request and send a fresh request. Have the supplier quote again. Record and approve the response, check the delivery address and place the replacement once. The supplier sees the old address on the old order and the new address on the new order. A cancelled order cannot be confirmed on site.
8. Confirm the new order, then press Confirm Delivery twice with the same page: one delivery confirmation exists and the order is Delivered.
9. If the office cancels at the same moment the supplier confirms, reports a problem or marks the order delivered, only the first change saves. The other person sees a refusal. Refresh both screens and compare the status and event history. If cancellation saved first, the order stays Cancelled. Otherwise the supplier’s answer stands. Review the new status before taking further action. Never replace an order on the assumption that cancellation succeeded.

Tests: `test_v2_service_address_to_crew.py`, `test_v2_site_correction_during_reassignment.py`, `test_v2_purchase_order_address_after_site_change.py`, `test_v2_purchase_order_replacement_after_address_change.py`, `test_v2_purchase_order_answer_races.py`, `test_v2_stale_edits.py`.
Not built: a way to change the address on an order already sent (it needs a new record, deferred); a screen for service-call order notices (that path exists only on the isolated rehearsal revision).

## Corrections before a first field visit

Use the practice company, synthetic contacts and captured mail. Repeat on a phone and a desktop.

1. In Customers, open **Contacts and sites for this customer**. Add a billing office as **Billing only** and a warehouse as **Service**. Confirm only the warehouse offers **Start a project here**. Set the office to **Billing and service** and press **Change**. Confirm the action appears.
2. On a practice project with a former work address, open **Saved site** and press **Change**. Save **Keep current link** and reopen the project. The link must remain. Select **No saved site** and **Save site** to remove it deliberately. Confirm the printed address stays unchanged.
3. On an open signing request, choose **Get link to copy or text**. Confirm that the number of captured emails stays the same. **Resend Invitation** can leave the original link active. To withdraw access, open **Void this signing request**, enter the reason and press **Void signing request**. Verify the old invitation no longer opens the document.
4. On a sent invoice, enter a payment amount and change **How paid**. Select **Accounting** and cancel the warning. The draft amount must remain. Leave again and confirm. Reopen the invoice and verify that no payment was posted.
5. In the header search, press Escape. Click the same field again and search for calendar. Open the Calendar result. Repeat by typing immediately after Escape.
