# Production SMTP Cutover & Active Project Contract Register (2026-12-21)

**Status:** Verified Operational · **Service:** Production (`Calibryatai`, `https://calibryatai.onrender.com`)

---

## 1. Verified Production SMTP Cutover (Option A)

- **Root Cause Resolved:** Production Postmark server (`ID 21128906`) was unapproved (`POSTMARK_412`), blocking all external customer emails (`bartgeleynse@gmail.com`, `allen.r.jacques@gmail.com`) while allowing only `@braymanconstruction.ca` recipients.
- **Active Configuration (Zero Code Changes — Existing `SmtpTransport`):**
  - `TRANSACTIONAL_EMAIL_PROVIDER=smtp`
  - `SMTP_HOST=mail.braymanconstruction.ca` · `SMTP_PORT=587` · `SMTP_STARTTLS=1`
  - `SMTP_USERNAME=joel@braymanconstruction.ca` · `SMTP_PASSWORD=<stored securely in Render only>`
  - `TRANSACTIONAL_FROM_NAME=Brayman Construction` · `TRANSACTIONAL_FROM_EMAIL=joel@braymanconstruction.ca`
  - `TRANSACTIONAL_REPLY_TO=joel@braymanconstruction.ca`
  - `OUTGOING_DOCUMENT_CC=ben@braymanconstruction.ca,joel@braymanconstruction.ca`
  - **Rollback Preserved:** Existing `POSTMARK_SERVER_TOKEN` and Postmark webhook credentials remain preserved in Render (zero credentials in repo).
- **Controlled External Inbox Verification (2026-12-21):**
  - Sent `PROPOSAL_INVITATION`, `SIGNING_INVITATION`, `CO_REVIEW_NOTICE`, and `SIGNING_COMPLETE` to external inbox `joel.brayman@gmail.com`; all returned `provider=smtp`, `status=ACCEPTED`, `error_code=null`.
  - Owner confirmed actual external Gmail receipt.
- **Owner-Authorized Customer Resends Executed (2026-12-21):**
  - **Bart Geleynse (`bartgeleynse@gmail.com`):** Resent `SIGN-2026-0001` (`CO-000003`, `$4,102.94`) → `provider=smtp`, `status=ACCEPTED` (`transactional_messages` ID `65`).
  - **Allen Jacques (`allen.r.jacques@gmail.com`):** Resent `SIGNING_COMPLETE` for `SIGN-2026-0002` (`CO-000004`, `$2,881.50`) and `SIGN-2026-0003` (`CO-000005`, `$3,972.35`) → `provider=smtp`, `status=ACCEPTED` (IDs `66`, `67`).
- **Future V2 Option Recorded:** **Resend** recorded as candidate V2 platform email provider ([PR #69](https://github.com/joelbrayman-collab/Brayman-Estimator/pull/69)); no Resend development or additional expenditure authorized.

---

## 2. Baseline Active Project Contract Register (Read-Only Audit, 2026-12-21)

| Project # | Project Name | Customer & Email | Draft Estimate / Value | Proposal | Contract in Calibrayt | Change Orders | Owner Review / Next Action |
|---|---|---|---|---|---|---|---|
| `BC-2026-0001` (27) | 40x80 Thickened-Edge Concrete Slab | Marc Bouliion (Solid Steel) — *missing email* | `EST-2026-0019` Draft ($56,356.42) | None | None | None | Add email; confirm status & agreed value |
| `BC-2026-0002` (28) | PAULUSSE & BONOKOSKI | Bruce McNulty (`bruce@lbchomes.com`) | `EST-2026-0020` Draft (unpriced) | None | None | None | Confirm estimating vs. active |
| `BC-2026-0003` (29) | Mike Pratt - Full Build | Mike Pratt Coach House — *missing email* | None | None | None | None | Add email; record scope/value |
| `BC-2026-0004` (30) | John Doxey | John Doxey (`johnedoxey@gmail.com`) | `EST-2026-0021` Draft (unpriced) | None | None | None | Complete pricing if active |
| `BC-2026-0005` (31) | Allen Jacques - Detached Garage | Allen Jacques (`allen.r.jacques@gmail.com`) | `EST-2026-0022` Draft ($131,959.38) | `PROP-2026-0001` Ready (*has `DRAFT WORDING` / `[__]` placeholders*) | None | `CO-000004` ($2,881.50) & `CO-000005` ($3,972.35) **EXECUTED**; `CO-000001` ($7,449.64) Draft | Upload existing signed base contract OR clean `PROP-2026-0001` → current-date CaliSIGN; review `CO-000001` |
| `BC-2026-0006` (32) | Bart Geleynse | Bart Geleynse (`bartgeleynse@gmail.com`) | `EST-2026-0023` Draft (unpriced) | None | None | `CO-000003` ($4,102.94) Approved, `SIGN-2026-0001` **Resent 2026-12-21** (expires Dec 26) | Upload existing signed foundation contract ($47,975 ref) or prepare close-in contract for Owner review |
| `BC-2026-0007` (33) | Hotston – Hardwood Flooring Install | Nicole Brown (`nicole@brownandco.design`) | `EST-2026-0024` Draft ($21,019.66) | `PROP-2026-0002` Ready (valid to 2027-01-16, clean Ontario terms) | None | None | Owner review & approval of `PROP-2026-0002` before sending |

---

## 3. Historical QuickBooks Invoices & Payments (Verified Zero-Duplication Rule)

- `Time & Money → Reconcile` (`/accounting/reconcile`, `app/services/accounting.py`) matches only invoices created in CalibraytAI and skips pre-existing QuickBooks invoices (`unknown_in_calibraytai`).
- **Rule:** Do **not** create `CustomerInvoice` records for amounts already invoiced or paid in QuickBooks. Keep historical billing in QuickBooks, upload a QuickBooks PDF Customer Statement under **Project → Documents**, and bill only *new* progress draws and Change Orders forward through CalibraytAI.
