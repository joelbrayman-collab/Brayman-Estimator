# CalibraytAI V2 — Accelerated Delivery Standard (Revised)

**Date:** 2026-12-21  
**Disposition:** **APPROVED STRATEGY — EXECUTION PARKED** (Two-cycle model and all nine governing conditions approved by Owner on 2026-12-21)  
**Execution status:** **PARKED** — no further V2 planning, implementation, deployment, onboarding, or incremental expenditure authorized until expressly directed by the Owner.  
**Authority:** Companion to [`docs/strategy/V2-OWNER-DECISION-2026-12-20.md`](V2-OWNER-DECISION-2026-12-20.md). Owner direction supersedes earlier proposed V2 schedules, cost models, and sequencing. Repository documentation is the source of truth, not chat.  
**Immediate priority:** Get Ben and Brayman Construction fully operational on the existing platform. V2 execution commences only upon explicit Owner authorization.

---

## 1. Governing Conditions (Owner Disposition, 2026-12-21)

1. **Compress actual elapsed development time — no fixed 8–10 week schedule.** Do not treat 8–10 weeks as an accepted baseline. Actively shorten elapsed calendar time through workstream completion in current operations, Cycle 1/2 parallel overlap, reuse of existing V1 modules, and continuous rolling verification.
2. **Defer incremental commercial infrastructure expenditure until approaching external onboarding.** Do not spin up paid commercial hosting/storage/monitoring upgrades early. Protect existing Brayman Construction data and operations immediately, while preserving PostgreSQL migration compatibility, object-storage abstractions, and tenant isolation throughout development.
3. **Maximize overlap between Cycles 1 and 2.** Do not impose artificial sequential gates between cycles where parallel execution is technically sound.
4. **Preserve genuine independent verification.** No agent shall be the sole independent verifier of its own implementation (implementer ≠ verifier across all code, UI/UX, financial, security, and Scenarios A–H checks).
5. **Complete existing approved workstreams in current platform operations.** Do not defer existing approved platform work (including PILOT, security fixes, Living Project P&L, QBO exchange/reconciliation, and 2027 statutory updates where applicable) into V2.
6. **Operate strictly within existing monthly agent subscriptions and usage allowances.** No additional expenditure is authorized.
7. **Maintain one authoritative repository-based development register.** Devin manages internal PRs, integration, verification, and defect resolution under one consolidated Owner-approved directive per cycle without repeated Owner intervention.
8. **Preserve all existing Brayman Construction functionality, data, and approved UI/UX designs** (Design Standard V1).
9. **Retain all mandatory Founding Contractor acceptance scenarios (Scenarios A–H) and commercial readiness gate requirements.**

**NO REDESIGN. NO DRIFT. NO DUPLICATION.**

---

## 2. Elapsed-Time Compression Strategy

Instead of running a serial 8–10 week sequence, elapsed V2 time is reduced through four concrete levers:

| Compression Lever | Mechanism | Schedule Impact |
|---|---|---|
| **1. Complete approved V1 work in normal operations (Pre-V2)** | Land PR #19 (security), PILOT-003 (PRs #33/#34), Living Project P&L Gate 2, 2027 CRA statutory rates, and immediate Brayman backup protection during ongoing Brayman adoption — not inside V2. | Removes ~30–35% of work from the V2 critical path before V2 even starts. |
| **2. Overlap Cycle 1 & Cycle 2 (no stop-and-wait boundary)** | Start Cycle 2 (`ServiceWorkOrder`, Quick Quote, Pricebooks, starter trade content, CSV import) in parallel as soon as Cycle 1 merges the minimal shared schema contracts (`TradeProfile`, `ClientContact`/`ClientLocation`, per-org config). | Cuts ~2–3 weeks of idle sequential wait time (~40–50% overlap between cycles). |
| **3. Defer commercial infra cutover to pre-onboarding window** | Develop and test against existing local/Practice environments using Postgres-compatible SQLAlchemy/Alembic and storage abstractions; execute Managed PostgreSQL + S3/R2 + monitoring cutover and DR drill once right before Scenarios A–H gate. | Eliminates early infra spend and avoids double-migrating mid-build. |
| **4. Continuous rolling independent verification** | Run cross-agent independent verification on each completed capability slice as internal PRs merge, rather than queueing all verification into a separate post-build cycle. | Compresses final Scenarios A–H Readiness Gate to final integration & working-week validation only. |

*Result:* No fixed calendar commitment is assumed; actual elapsed time is governed by real capacity and technical dependencies on the shortest reliable path once V2 is authorized (targeting significantly less than the rejected 8–10 week serial estimate).

---

## 3. Independent Verification Separation-of-Duties Matrix

No agent may act as the sole independent verifier of its own implementation:

| Implementation Owner | Primary Build Responsibility | Independent Verifier(s) (Mandatory) |
|---|---|---|
| **Devin** | Architecture, DB migrations, tenant-isolation audit, service/financial backend, infra cutover, QBO integration, PR integration | **Cursor** (independent functional, security, and end-to-end scenario verification) + automated test suite |
| **Cursor** | Design Standard V1 UI/UX views (Onboarding, Super-Admin, Service Work Orders, Dispatch, Quick Quote, Pricebook, Field Service, Dashboard KPIs) | **Devin** (independent Playwright/browser, functional, tenant-isolation, and DS V1 compliance verification) + **GPT** (product/commercial review where applicable) |
| **Claude** (under Devin) | Bounded mechanical backend CRUD, string sweeps, CSV importers/exporters, starter trade packs, regression & cross-tenant test suites | **Devin** (architecture, code, and test review) + **Cursor** (end-to-end UI/scenario IV) |
| **Final Gate (Scenarios A–H)** | Consolidated platform release on pre-onboarding commercial stack | Cross-verified end-to-end with strict implementer ≠ verifier attribution recorded per scenario before Owner gate approval |

---

## 4. Revised Two-Cycle Delivery Architecture

> **Pre-V2 Baseline (Current Platform Operations — Ongoing Now):**  
> Ben & Brayman Construction operational adoption; immediate Brayman data backup protection; completion of existing approved workstreams including security PR #19, PILOT-003 (PRs #33/#34), Living Project P&L, QBO exchange/reconciliation, and 2027 statutory updates as directed by the Owner.

### Cycle 1 — Multi-Company Commercialization & Financial Core

- **Governance:** One consolidated Owner-approved directive (`V2-CYCLE-1`). Internal PRs managed and merged by Devin without separate Owner approval cycles.
- **Complete Functional Scope:**
  - **Multi-Company & Tenant Isolation:** Verify inherited ownership and all access paths (no blanket schema changes); remediate actual cross-tenant access paths, notifications, exports, background jobs, and AI retrieval; migrate global single-tenant env vars (`OUTGOING_DOCUMENT_CC`, `CO_TEXT_GROUP_NUMBERS`, `CO_SIGNING_ALERT_EMAILS`, reminders) to per-org DB configuration; distinguish and remove actual Brayman hardcoding (proposals, CaliSIGN consent, mobile CO review, email fallbacks) while preserving legitimate configuration, fixtures, and historical Brayman records; add Admin MFA.
  - **Company Administration & Configuration:** Super-Admin console (org CRUD, 6-month complimentary trial & agreed post-trial rate tracking, adoption/usage metrics); independent company creation & guided invite onboarding; `TradeProfile` + multi-trade configuration (one codebase, no customer branches); `ClientContact` (multi-contact) and `ClientLocation` (multi-property); role presets & wage privacy; per-org tax/overtime/contract-template settings.
  - **Commercial Financial Core:** Branded invoice PDF & email delivery (deposit, progress, service, final); direct Record Payment UI & AR aging/reminders; Change Order internal cost capture; job & company operational profitability rollup (approved labour × LLR + actual receipts + committed POs + CO deltas); applicable construction holdbacks (confirmed with founders); live accounting integration verification (QBO and/or founder-confirmed accounting workflow).
  - **Architecture Preservation (Zero Early Infra Spend):** Maintain strict PostgreSQL migration compatibility and storage abstraction across all Cycle 1 changes without incurring premature commercial hosting costs.
- **Existing Functionality Reused:** `organizations.py` fail-closed scoping; `access_domains.py` + `FIELD_ONLY` wall; `labour_cost_profile.py` + `payroll_statutory.py`; `pricing_engine.py` + `project_baseline.py`; `accounting.py` (`CustomerInvoice`) + `quickbooks_online.py` + `accounting_project_sync.py`; `signing.py` (CaliSIGN); `proposals.py`; `project_controls/`; `brand_profile.py`.
- **Technical Dependencies:** Reconciled authoritative repository register on V2 restart (`V2-OWNER-DECISION-2026-12-20.md` Restart Instructions); Owner founder interviews to confirm accounting software and holdback requirements; any remaining pre-V2 approved workstreams merged to `main`.
- **Parallel Development Opportunities:**
  - **Track 1A (Devin):** Access-path tenant-isolation audit & fixes, per-org config architecture, financial profitability & QBO live verification, PR integration.
  - **Track 1B (Claude under Devin):** Hardcoding sweep (verified against legitimate fixtures), `TradeProfile`/`ClientContact`/`ClientLocation` models & migrations (Devin-reviewed), cross-tenant & financial regression tests.
  - **Track 1C (Cursor):** Super-Admin UI, Guided Onboarding Wizard UI, Branded Invoice/Payment/AR UI, Job/Company Profitability UI, Contract Template Editor UI (all DS V1).
  - **Early Cycle 2 Overlap Trigger:** As soon as `TradeProfile` and `ClientLocation` contracts merge in Cycle 1, Cycle 2 tracks launch immediately in parallel.
- **Acceptance Criteria:** Zero cross-org data/notification/export leakage across test orgs (Scenario E baseline); new company provisioned and configured in <60 min without developer CLI (Scenario D baseline); penny-exact LLR, CO cost, branded invoices, payments, Job P&L, and verified accounting exchange (Scenario F); zero regressions to Brayman Construction data, workflows, or Design Standard V1.
- **Automated Testing Requirements:** Full pytest suite passing (0 failures) + automated cross-tenant isolation tests across routes/APIs/exports + penny-exact financial & idempotent accounting sync tests.
- **Independent Verification Requirements:** Cross-agent IV per Section 3 matrix (Cursor verifies Devin/Claude backend, tenant isolation, and Scenario F math; Devin independently verifies Cursor UI/UX via browser/Playwright and DS V1 checks).
- **Critical Path:** `Restart Reconciliation → Tenant Isolation & Shared Schema Contracts (TradeProfile / ClientLocation / Per-Org Config) → Financial Core (Invoice/Payment/P&L/Accounting) → Rolling Cross-Agent IV`.
- **Expected Duration:** Shortest reliable path within existing monthly agent allowances (no fixed calendar schedule; overlaps directly into Cycle 2).

---

### Cycle 2 — Multi-Trade & Service Operations, Pre-Onboarding Infrastructure Cutover & Readiness Gate

- **Governance:** One consolidated Owner-approved directive (`V2-CYCLE-2`). Internal PRs managed and merged by Devin without separate Owner approval cycles.
- **Complete Functional Scope:**
  - **Service-Based Contracting:** `ServiceWorkOrder` end-to-end lifecycle (intake without full project → assignment → emergency/urgent dispatch → integrated company calendar → mobile Field Today cards → <1 min time & parts entry → photos → on-device customer sign-off → <2 min T&M or Flat-Rate invoice → payment → service history → job margin → recurring maintenance as confirmed with founders).
  - **Quick Quotes, Pricebooks & Trade Content:** 1-screen Quick Quote (<5 min) with 1-click conversion to Work Order or Project (zero duplicate entry); company-maintained Trade Pricebooks (material, labour, flat-rate/T&M service items), assemblies, reusable estimate templates, and equipment hourly/daily costing (as confirmed); 1-click PDF/email PO send; configurable inspection/safety checklists; Warranty Register & handover PDF; starter trade content packs (GC, Electrical, Plumbing, Steel — confirmed via founder interviews before finalization; no dedicated specialty calculation engines unless demonstrated need).
  - **Dashboard, Portability, Training & Support:** Actionable Owner Dashboard KPIs (Active Jobs/Calls, Open Quotes, Unpaid AR, Margin Alerts); CSV Import Wizard (customers, suppliers, pricebook) + Full Company Data Export ZIP + privacy/terms & offboarding; concise role-based training guides & PILOT support alignment; lightweight in-app feedback/support workflow.
  - **Pre-Onboarding Commercial Infrastructure Cutover (Deferred Spend Window):** Provision approved Managed PostgreSQL + S3/R2 document/photo storage + automated daily backups + tested DR restore drill + uptime/error monitoring immediately prior to final Readiness Gate verification. Evaluate **Resend** as a candidate V2 platform transactional email provider alongside contractor-owned SMTP (recorded 2026-12-21; no Resend development or additional expenditure authorized at this time).
  - **Founding Contractor Readiness Gate:** Full independent verification of **Scenarios A–H** and all commercial readiness conditions before Owner authorizes external invitations.
- **Existing Functionality Reused:** `field.py` / `field_operations.py` / `field-ds.css` mobile shell; `time_entry.py` + `receipts.py` + photo pipeline; `schedule.py` company calendar; `cost_item.py` + `assembly.py`; `estimates.py` + `proposals.py` + `signing.py`; `punch_list.py` + `final_walkthrough.py`; `training/` framework; PILOT (completed in current platform operations, extended here with Service/Invoice read tools and tenant-isolation verification); `needs_attention.py` + `home_planning.py`.
- **Technical Dependencies:** Cycle 1 shared schema contracts (`TradeProfile`, `ClientLocation`, Invoice/Payment/P&L) — **not** full Cycle 1 completion; Owner founder interviews with Matt Lee, Terry, and Marc Boulion (including confirmation of Solid Steel's operating model, recurring maintenance, equipment costing, and holdbacks) before finalizing starter trade packs; Owner approval for pre-onboarding commercial infra cutover.
- **Parallel Development Opportunities:**
  - **Track 2A (Devin):** `ServiceWorkOrder` backend & financial wiring, PILOT Service/Invoice read tools & AI tenant-isolation verification, pre-onboarding Postgres/S3/DR cutover, Readiness Gate package.
  - **Track 2B (Cursor):** Service Work Order & Dispatch UI, Quick Quote UI, Mobile Field service cards & touch signature pad, Pricebook/Checklist UI, Owner Dashboard KPIs, CSV Import Wizard UI (all DS V1).
  - **Track 2C (Claude under Devin):** Starter trade packs (Electrical, Plumbing, Steel, GC), CSV import/export parsers, Warranty Register CRUD, training quick-start guides, Scenario A–H automated E2E test scaffolding.
- **Acceptance Criteria:** All **8 Mandatory Scenarios (A–H)** pass independently on the pre-onboarding commercial stack with zero critical/high essential defects:
  - **Scenario A:** Full service call (<1 min time, <2 min invoice, accurate profit) with no construction project.
  - **Scenario B & C:** Quoted installation and full construction project with zero duplicate entry and live budget/profitability updates.
  - **Scenario D:** Independent company onboarding + CSV import in <60 min with zero developer intervention.
  - **Scenario E:** Multi-company isolation verified across UI, API, file storage, accounting, exports, notifications, background jobs, and PILOT AI retrieval.
  - **Scenario F:** Financial integrity re-verified across both Project and Service workflows.
  - **Scenario G:** Operational resilience (Managed Postgres, automated backups, tested restore drill, monitoring/alerts).
  - **Scenario H:** Independent working-week simulation across all founding trades with zero routine Owner or developer intervention.
- **Automated Testing Requirements:** Full pytest suite passing (0 failures) + Playwright desktop/mobile E2E tests for Service Call, Quick Quote, Mobile Field sign/invoice, CSV Import, and PILOT cross-tenant isolation probes.
- **Independent Verification Requirements:** Cross-agent IV per Section 3 matrix covering all 8 Scenarios (A–H), usability timing targets, DS V1 preservation, and Brayman regression check, culminating in a signed Readiness Gate Verification Report for Owner sign-off.
- **Critical Path:** `Shared Schema Contracts (Cycle 1 overlap) → ServiceWorkOrder + Quick Quote + Pricebooks → Mobile Field Service + Trade Packs + CSV Portability → Pre-Onboarding Postgres/S3/DR Cutover → Cross-Agent IV of Scenarios A–H → Owner Readiness Gate Sign-Off`.
- **Expected Duration:** Shortest reliable path within existing monthly agent allowances (overlapping Cycle 1; no fixed calendar schedule).

---

## 5. Single Authoritative Repository Register Rule

- When V2 is explicitly authorized to restart, Devin shall reconcile the latest `main` and deployments against `V2-OWNER-DECISION-2026-12-20.md` and maintain **one authoritative repository-based atomic Founding Contractor Development Register** under `docs/strategy/` (splitting bundled requirements with differing priorities, tracking exact status, dependencies, parallelism, agent assignment, and onboarding-blocker vs six-month-refinement allocation).
- The preliminary Dec 20 V2-001 reconnaissance artifacts remain unverified reference snapshots only and are superseded by [`docs/strategy/V2-OWNER-DECISION-2026-12-20.md`](V2-OWNER-DECISION-2026-12-20.md) and this standard.
- **No further V2 planning iterations are required.** Immediate focus remains Ben and Brayman Construction operational adoption until the Owner explicitly authorizes V2 execution.
