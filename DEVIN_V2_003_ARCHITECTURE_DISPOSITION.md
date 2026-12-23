# DEVIN CONSOLIDATED ARCHITECTURE DISPOSITION — V2-003

**Date:** 2026-12-23  
**Reviewer:** Devin  
**Directive Reviewed:** `CALIBRAYT_V2_MASTER_IMPLEMENTATION_DIRECTIVE.md` (`docs/v2-003-master-directive` @ `e3502d0`)  
**Codebase Baseline Inspected:** `joelbrayman-collab/Brayman-Estimator` `origin/main` @ `d37aafe804ad561716f37cb1aa42c7631e92acb9`  
**Disposition:** **ACCEPT WITH 5 TARGETED TECHNICAL CLARIFICATIONS** (no re-architecture; Claude may begin Cycle 1 non-migration implementation on `v2/integration` immediately; Alembic migrations remain gated on Owner approval per wave below)

---

## 1. Verified Baseline, Branches & Open PRs

| Item | Verified State on `origin/main` (`d37aafe8`) | Architectural Impact |
|---|---|---|
| Base / Head | `main` @ `d37aafe804ad561716f37cb1aa42c7631e92acb9`; directive branch `docs/v2-003-master-directive` @ `e3502d0` (+1 commit) | `v2/integration` must branch from `d37aafe8` (or latest operational `main` once Lane O merges). |
| Alembic Head | Single head `f5d8e1a4b7c9` (`migrations/versions/f5d8e1a4b7c9_proposal_acceptance_requested_start.py`, 96 revisions total) | Clean single-head baseline. |
| Python Runtime Pin | `.python-version` = `3.9.6` | Validate Python 3.11+ compatibility in isolation; no silent runtime cutover. |
| Browser Gate Baseline | `337` tests across `29` evidence files (restored in `d37aafe8`) | Preserve all 337 checks; increment only for evidenced V2 additions. |
| Health Route | No `/health` or `/healthz` route exists in `app/__init__.py` or `app/routes/` | P11 may add `/healthz` cleanly without route collision. |
| Open PRs | `#86` (`claude/project-archive-folder`, 0 migrations), `#36` (`claude/button-standard`), `#34` (`claude/pilot-calibraytai-backend`), `#33` (`cursor/pilot-ui-calibrayt-20261215` → `#34`), `#19` (`fix/audit-20261211`), `#18` (`feature/cal-voice-commands`) | Do not duplicate; reconcile `#19` (P1/security) and `#34`/`#33` (P10 PILOT) per directive before extending. |
| In-Flight Branch | `origin/claude/proposal-workflow-live` @ `6d504259` (+6 commits ahead of `d37aafe8`) adds migration `h7f0a3c6d9e1_signing_participant_requested_start_date.py` | **Migration serialization dependency:** when `claude/proposal-workflow-live` merges to `main`, V2 migrations must rebase onto `h7f0a3c6d9e1`. |
| Production Separation | Production runs Render Starter SQLite/local disk; automated daily backup + verified DR restore drill remain unconfirmed | **Unresolved Lane O continuity risk:** keep operational backup/restore verification running immediately and independently of V2. Zero Production access/changes from V2. |

---

## 2. Register & Readiness Coverage Verification

- **Master Register (`02-Master-Feature-Function-Register.csv`):** **110 / 110** unique IDs (`V2-001`..`V2-110`) mapped in the Appendix with **0 group mismatches** (`81` Group A, `26` Group B, `3` Group C).
- **Founding Contractor Readiness (`03-Founding-Contractor-Readiness-Package.md`):** **35 / 35** items (`FC-001`..`FC-035`) mapped across P1–P11.
- **13-Point Readiness Gate (Directive §15):** Confirmed `01-Executive-Reconnaissance-Report.md:290` references §15 without reproducing the verbatim bullets. The 13 derived evidence checks in Directive §7 cover all V2-001 domains; keep reconciliation open before external founder certification.

---

## 3. Targeted Technical Clarifications (Binding on P1–P11)

1. **Work-Reference Constraint Split (Strict XOR vs. At-Most-One):**
   - **Job-only tables** currently with `project_id nullable=False` (`CustomerInvoice`, `FieldReceipt`, `FieldMaterialRequest`, `DeliveryConfirmation`, `ExtraWorkReport`, `DailyJobSummary`, `AccountingProjectLink`, `ProjectDirectCostActual`, `MaterialRequirement`, `ProjectPunchListItem`, `ProjectCloseoutRecord`, `SigningRequest`): when expanded for Service Work Orders, enforce strict XOR `(project_id IS NOT NULL) <> (service_work_order_id IS NOT NULL)` and same-org parent validation.
   - **Company-capable tables** (`LabourTimeEntry`, `CompanyAppointment`, `DocumentLink`, `QuickBooksOnlineEvent`, `FieldOperationEvent`): preserve valid company-only rows (`project_id IS NULL AND service_work_order_id IS NULL`) using **at-most-one** `NOT (project_id IS NOT NULL AND service_work_order_id IS NOT NULL)`.
   - **`Estimate.project_id` remains `nullable=False`** (confirmed correct in P8 — `QuickQuote` stays independent and never fabricates a dummy `Project`).

2. **`Proposal` & `SigningRequest` Non-Project Source Contract (P8/P9):**
   - `Proposal.estimate_id` and `Proposal.estimate_version_id` already use `ondelete="SET NULL"`, while `SigningRequest.project_id` is currently non-nullable. P8/P9 must include `SigningRequest.project_id` (and verify `Proposal` source columns) in the work-reference migration wave so QuickQuote proposals and Service Work Order completion approvals execute through CaliSIGN without creating dummy `Project` rows.

3. **Inherited Tenant Ownership Audit (P1/P2/P4):**
   - Child tables without an `organization_id` column (`ProposalSection`, `ProposalLineItem`, `EstimateVersion`, `EstimateSection`, `EstimateLineItem`, `SigningParticipant`, `SigningEvent`, `SigningTokenAccessAttempt`, `SigningConsentVersion`) inherit org ownership through their parent FK. Keep queries scoped through parent joins (or add composite FKs only where approved); do not blindly backfill `organization_id` from `ORG-001`.

4. **Money, Privacy & Authorization Invariants (Confirmed Sound):**
   - `Decimal` + existing quantizer; net material cost × `(1 + markup)` separate from supplier discount; `OrganizationPersonCostProfile` sole LLR source (never copy 2026 CRA rates into 2027); `FIELD_ONLY` strictly walled off from wages/margins/office financials; `monitor.py` + `project_performance.assemble_project_labour_cost` as single P&L assembler; append-only `InvoicePayment` / allocation ledger deriving `amount_paid` atomically; per-org settings replacing `OUTGOING_DOCUMENT_CC`, `CO_TEXT_GROUP_NUMBERS`, and `CO_SIGNING_ALERT_EMAILS` with explicit Brayman-only legacy binding.

5. **Cursor Independence & Non-Author Attribution (§7):**
   - Cursor independently verifies all Claude-authored PRs and Milestones 1 & 2 from a clean checkout.
   - Any retained component authored by Cursor (including PR `#33` PILOT UI `cursor/pilot-ui-calibrayt-20261215` and any Cursor-authored release-gate changes) is assigned to **Devin** (non-author) for independent verification with explicit attribution in the signed report.

---

## 4. Serialized Migration Approval Bundle (Gated — Do Not Generate Until Owner Approves)

Directive §1.5 describes data contracts only and does **not** grant Alembic migration permission. Claude may immediately implement interfaces, services, in-memory fakes, calculations, templates, and tests on `v2/integration` while requesting explicit Owner approval per wave:

| Wave | Packages | Scope Summary | Parent Revision Dependency |
|---|---|---|---|
| **M1** | P1, P2 | Org lifecycle/trial/scoped settings, `TradeProfile` + org M2M, Admin TOTP MFA/recovery, `ClientContact`, `ClientLocation`, inquiry, document storage metadata | `f5d8e1a4b7c9` (rebase to `h7f0a3c6d9e1` once `claude/proposal-workflow-live` merges) |
| **M2** | P4, P7 | Per-org contract template versions, payment milestones, append-only invoice payments/allocations, QBO invoice/payment sync links | M1 |
| **M3** | P8, P9 | `QuickQuote` + revisions/lines, pricebook/equipment rate schedules, `ServiceWorkOrder` + assignments/usage/recurrence, nullable expansion + XOR / at-most-one constraints on job-linked tables above | M2 |
| **M4** | P10, P11 | PILOT-003 (#34) tables + per-org AI budget ledger, CSV import batch audit, support escalation, backup/retention metadata | M3 |

*(At release boundary, collapse approved revisions per release tooling's one-revision-per-release rule and rehearse on disposable SQLite + PostgreSQL.)*

---

## 5. Two Integration Milestones & Go-Ahead

- **Milestone 1 (O + P1–P7 + P10/P11 shared controls):** Verified against Ben regression, Scenarios D/E/F core, approved commercial path, financial reconciliation, role isolation, and upgrade compatibility.
- **Milestone 2 (P8–P11 merged into verified core):** Clean-checkout rebuild, full `V2-execution-register.csv` child reconciliation, Scenarios A–H including four-trade independent week, compensation isolation, and local restore drill.
- **Go-Ahead:** **APPROVED FOR HANDOFF TO CLAUDE** on `v2/integration` (branched from `d37aafe8`) for non-migration work + `docs/strategy/V2-execution-register.csv` initialization. Alembic revision generation for Waves M1–M4 remains held pending Owner migration approval.
