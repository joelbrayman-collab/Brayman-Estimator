# Ben's five days, and handing a project from estimate to crew (28 Dec 2026)

Source-ready text for Ben's onboarding, Ben's First Day, Ben's Operating Guide and the project handoff. Synthetic practice data only. Nothing here is published. Every line is a screen or message that exists in the app on this branch.

The live copies are: Getting started (`app/services/onboarding.py`), Ben's Operating Guide (`app/templates/training/ben_guide.html`), the onboarding email (`ben-onboarding-email.html`) and the First Day manual source (`render_first_day_manual.py`). The dated archives stay as they are: `bens-first-day.pdf`, `v1-first-day-checklist.md` and `docs/storybook/editions/2026-10-18-refined/`.

## The five days

| Day | Work | Where |
|---|---|---|
| 1 | Company profile, customers and active projects, estimates, proposals, contracts, Change Orders. **Before approving an estimate press View Estimate, then read the Live P&L.** | Getting started, Operating Guide |
| 2 | Calendars, phone feed, crew schedule. | Calendar |
| 3 | Invite crew, phones, hours policy, a full working day. **Crew send time on the iPhone; you record your own with Record time; approve, return or correct.** | Field Today, Approve time |
| 4 | Suppliers, purchase orders, deliveries, receipts. | Purchasing, Receipts Inbox |
| 5 | How we price, Project → Performance, QuickBooks CSV and Check QuickBooks. | Admin and Time & Money → Accounting overview |

## Direct View Estimate and the Live P&L

1. Estimator → the project → Pricing. Under **Your decision**, check the customer total including HST for this version.
2. **View Estimate** opens the detailed version under review in a new tab. Looking approves and sends nothing.
3. Open **View Project P&L** and compare costs with pre-tax revenue. Account for embedded profit before adding margin. **Live P&L** shows revenue, cost, margin and profit. Changing By others, a client budget, a pass-through at cost or the crew recalculates it. Saving re-prices the working version only; an approved or sent version never changes.
4. Project economics show only to a person who may see them, and crew cost only to a person who may see employee cost.
5. On the estimate version page, the button **Email <first name> for approval** sends the estimate to the owner with its project P&L attached. When they approve, the pricing locks and the proposal is built.
6. The project-wide Living P&L net-profit rollup is not built. Use the Live P&L and Project → Performance.

## Time: Office or Field, and corrections

- Field: Field Today → Enter time (or My time) → Send time. It is Submitted and is not labour until approved.
- Office: on a project, Record time records your own time (`/time/new`). It is the same timekeeping.
- Approve time (or a project's Review time): Approve, or Return with a reason; the worker fixes it and sends it again. A page opened before a second return says so and changes nothing.
- An approved entry is corrected with a reason: "Approved time corrected. The original entry is kept." The old one shows as Replaced; History keeps every step.
- A wrong client on a project is fixed on the project's "Who is the client?" page. Do not make a second project.

## Proposal follow-up and daily reminders

On an eligible issued proposal, select **Send Reminder**. Check recipients, edit Subject and Message and review the link notice. Use **Close** to cancel or **Send once** for one follow-up in the isolated test site. This leaves the expiry date unchanged.

`flask reminders send-due` runs every 15 minutes. The company's own reminder time and latest time (`/operations/reminders`, owner or System Administrator) decide when it may send. A custom time runs beside the automation, and a person still gets one reminder a day. "Make reminders now" sends once and answers "Not reminder time" outside the window. Texts need the person's choice, their consent and texting switched on; otherwise "Texts not switched on" and the reminder stays in the app.

## Correct a site before delivery

Choose Service for the work address and Billing only for a separate invoice address. If the same address serves both purposes, select Billing and service and press Change. Check that Start a project here appears beside the work address.

On an existing project, open Saved site. Choose Change to replace a site. If the old address is no longer a work site, Keep current link preserves the record. To unlink it, select No saved site and press Save site. The printed address stays the same.

In Customers, open the customer and find Contacts and sites for this customer. Choose Edit beside the site, correct the address and select Save site. Ask the crew to refresh Today and confirm the destination. Sent quotes keep their original address. If someone else changed the same field, review the current value before saving again.

Compare both addresses in the warning on each affected open purchase order. Editing a site leaves issued orders unchanged and sends no supplier notice. Contact the supplier directly. If a replacement is needed, cancel the original with a reason, confirm cancellation, then withdraw the request and send a fresh one. Record and approve the new supplier quote. Verify the address before placing the replacement. If you cancel as the supplier confirms, reports a problem or marks delivery, only the first change saves. If you save first, the order stays Cancelled. If the supplier saves first, their update stands. Refresh and check for Cancelled before placing a replacement.

## Handing a project to the crew

1. Customer and project exist and the project is Active; the client is correct.
2. Estimate approved (View Estimate read, Live P&L read), proposal accepted, contract signed through CaliSIGN. Never backdate. A paper-signed contract is uploaded under Project → Documents.
3. Plans are in Project → Documents so the crew see them.
4. Work items added, dates set and a crew assigned on the Company Calendar. It shows on Field Today and Field → This week.
5. Hours policy saved. The crew's phones are set up.
6. First day on site: crew send time, Capture and Receipts; you approve time and read the Receipts Inbox.
7. A change on the job is a Change Order, approved from the review link. It is not a new estimate.

## Practising safely, and reset

The Training Centre uses the fictional Harbour Lane company: nothing there touches a real job, customer or supplier. Building the practice environment again adds what is missing and never clears progress or passwords. The app has no reset button. A fresh practice company is an operator job on the Training site only (`docs/operations/training-site.md`: stop the service, move the old database aside, deploy, `flask db upgrade`, `flask training build-environment`). It is never done on Production, and not done by this build.

## Help, Training Centre and PILOT

Ben's Operating Guide is read only by Office and Owner trainees on the Contractor pathway. A Field trainee is sent back to My training and cannot write a note on it. Each lesson link appears only when the lesson is in the person's own pathway. In Office, use **Cal** in the header to find a record by name or number. Check the company and job. Choose **Help** for Getting started or open a Training Centre lesson. PILOT chat is unavailable on hosted Practice.
