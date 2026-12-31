# V2 documentation audit against the application (28 Dec 2026)

> [V2 field trial status · December 30](v2-field-trial-status.md) covers release 1152, Practice access and outstanding checks.

Offline record. Nothing here is published, sent or changed in the product. Patches 377 and 378 and this file are the documentation corrections made from this branch.

Source scope covers Claude’s checkout at 846ccbed. Missing inputs below refer to that checkout only. The Mac edition reconciles the walkthrough with the purchase order race tests on 4b496700. Partially verified by Cursor IV-002 on 4b496700 against ac9ee365. All six ordering tests and both replacement tests passed. Walkthrough step 9 matches both outcomes. The revised lessons, guides and manual supplement await independent review.

## What was checked and what was found

| Item | Path | Finding | Action |
|---|---|---|---|
| Training Centre lessons | `app/training/*.py` | Site address correction and the purchase-order address notice were missing | Done in 377 (C17 Add sites, M08 Sign and send) |
| Ben's Operating Guide | `app/templates/training/ben_guide.html` | Same two behaviours missing from the midday step | Done in 378 |
| Five-day and handoff text | `docs/operations/ben-v2-five-day-and-project-handoff.md` | No section on address changes | Done in 378 ("When a job address changes") |
| Field-test walkthrough | `docs/testing/v2-field-test-walkthrough.md` | Nothing on site correction, issued-order notice, cancel and replace | Section added in this change |
| User manual | `docs/operations/calibraytai-v1-user-manual.md` | Titled V1, dated 8 Oct 2026. Has no sections for service calls, Field Today beyond two mentions, Approve time, purchase orders, deliveries, Receipts Inbox, View Estimate, Live P&L, holdback or the Training Centre. No V2 manual exists in the repository | Missing source recorded. A V2 manual needs an owner decision on scope; not written here |
| Contextual help | `app/presentation/help_content.py` | Topics exist for Change Orders and Confirm Delivery. No topic for purchase orders or customer sites | Proposed text below. It is app code, so not edited |
| PILOT guidance | `app/services/pilot_reads.py`, `tests/test_v2_pilot_reads.py` | Read-only service; no guidance text for sites or orders found. No separate PILOT document in the repository | Missing source recorded |
| Storybooks | `docs/storybook/supplier-editions/` | `MISSING-INPUTS.md` already lists the inputs absent from the repository (fonts, chapter text, screens, brand, logo). No book can be rebuilt here, and the new pages are not rendered | Nothing built. Codex to rebuild where the inputs exist |
| Storybook site | `docs/storybook/editions/2026-10-18-refined/` | Zip archives and a manifest only, untouched | None |
| Website sources | `tools/hosting/deploy_calibrayt_website.sh`; `calculation-engines/*/website-source` | The deploy script only. There is no source for calibraytai.com or www.calibraytai.com in the repository. The engine folders are calculator sites | Missing source recorded. Not published |
| First Day manual | `docs/operations/render_first_day_manual.py`, `bens-first-day.pdf` | Codex owns the PDF; not checked here | None |

## Proposed contextual help text (for Codex to place; not in the app)

Purchase orders. What: an order is signed and sent to the supplier, and is agreed when they sign and confirm it. Do: place it from the project's requests page; cancel it with a reason the supplier sees; to order again, withdraw the request and send it again. If the job address changes after the order was sent, the order keeps the address it was sent with and a notice shows both: tell the supplier, or cancel and place again. Next: confirm the delivery when it arrives.

Customer sites. What: a site is a place where the customer's work is done. Do: Contacts and sites, then Edit beside the site to correct the address. The crew's phone shows the corrected address on its next load; a quote already sent keeps its address. Next: check the crew's Field Today card.

## Not documented anywhere, recorded not invented

- How a service-call purchase order is surfaced to the office (rehearsal revision only).
- Any history of a site's earlier addresses (not kept).

## Added after the first audit

`docs/operations/v2-user-manual-supplement-2026-12-28.md` is the V2 manual supplement (site corrections, orders already sent, safe retry, PILOT limits as the code has them). The existing manual in this checkout is the V1 file. If the Mac manual is a different file, paste the supplement's sections into it.
