# CalibraytAI — Project Status

**Updated:** 2026-12-21  
**Active Operational Priority:** **V1 — Ben and Brayman Construction full operational adoption**  
**V2 Program Status:** **APPROVED STRATEGY — EXECUTION PARKED**

---

## 1. Governing Direction

- **Immediate Priority (Active):** Redirect all available development resources toward getting **Ben and Brayman Construction** fully operational on CalibraytAI V1. Complete existing approved functionality, resolve outstanding defects, and ensure everyday reliability and usability. Prioritize operational functionality over additional planning exercises.
- **V2 Program (Parked):** V2 planning is **closed and parked** under Owner approval (`2026-12-21`). No further V2 planning, V2 development, external onboarding, or incremental expenditure is authorized until explicitly directed by the Owner.
  - **Approved V2 Model:** Two consolidated development cycles, maximum parallel execution, continuous independent verification (no agent sole verifier of its own work), no arbitrary timeline, strictly within existing monthly agent allowances, deferred commercial infrastructure expenditure until approaching external onboarding, and **BMR / Home Hardware** strategic opportunity preserved.
  - **Design & Continuity Rule:** **NO REDESIGN. NO DRIFT. NO DUPLICATION.** Preserve all existing Brayman Construction functionality, data, and Design Standard V1.

---

## 2. Authoritative Documents vs. Preserved Preliminary Artifacts

| Category | Path | Authority |
|---|---|---|
| **Immediate Resume / Handoff** | [`docs/session-handoff.md`](docs/session-handoff.md) | **Authoritative** — current V1 resume point and operational handoff |
| **Platform Constitution** | [`docs/platform-constitution.md`](docs/platform-constitution.md) | **Authoritative** — highest-order platform law |
| **V2 Owner Decision Record** | [`docs/strategy/V2-OWNER-DECISION-2026-12-20.md`](docs/strategy/V2-OWNER-DECISION-2026-12-20.md) | **Authoritative** — V2 commercial strategy, scope, deferrals, restart instructions |
| **V2 Accelerated Delivery Standard** | [`docs/strategy/V2-ACCELERATED-DELIVERY-STANDARD-2026-12-21.md`](docs/strategy/V2-ACCELERATED-DELIVERY-STANDARD-2026-12-21.md) | **Authoritative** — approved 2-cycle model & 9 governing conditions (PARKED) |
| **V2 Strategy Index** | [`docs/strategy/README.md`](docs/strategy/README.md) | **Authoritative** — index of governing vs. superseded planning artifacts |
| **V2-001 Preliminary Reconnaissance** | [`docs/strategy/recon-2026-12-20/`](docs/strategy/recon-2026-12-20/) | **Preserved Reference Only** — unverified 2026-12-20 baseline; cost models ($120/day, $10k), fixed 8–10 wk schedule, and March 2027 date are **superseded** |

---

## 3. Current Platform Baseline (Verified 2026-12-20 / 2026-12-21)

| Environment / Target | Observed State | Notes |
|---|---|---|
| **Production** (`https://calibryatai.onrender.com`) | Commit `cd492f200a` (PR #66, deploy `dep-dck28e8m7kps73brck30`) | `autoDeploy: no`; 1 GB local-disk SQLite on Render Starter (`0.5c-512mb`); manual backups last logged Oct 2026. Production deploys require explicit Owner approval. |
| **Practice** (`https://calibraytai-training-preview.onrender.com`) | Commit `2377c53265` (PR #64, deploy `dep-dck1gqrtqb8s73fitgj0`) | `autoDeploy: no`; free tier (cold-start latency expected). |
| **GitHub `main`** | Ahead of Production by PR #67 (`3a63dc25`, "Same as project address") + V2 strategy/closeout docs | Clean linear Alembic migration head `d3b6c9e2f5a7` (94 migrations). |

---

## 4. Current Outstanding V1 Operational Workstreams (Ben & Brayman Priority)

1. **Immediate Brayman Data Safety:** Verify and run a fresh Production SQLite backup (last documented in `docs/operations/v1-backup-log.md` on Oct 2026) and confirm rollback/recovery readiness without incurring new commercial infrastructure spend.
2. **Security Audit Closure (`PR #19` — `fix/audit-20261211`):** Complete review, merge, and Practice verification of request-body limits, security headers, sanitized tutor redirect, and `pypdf`/`certifi` upgrades.
3. **Production Parity & Ben Workflow Verification:** Sync Practice/Production (with Owner approval for Production) on PR #67 (`Same as project address`) and verify Ben's end-to-end daily workflows on real Brayman jobs (Customer → Project → Estimate → Proposal → Contract/CaliSIGN → Change Order iPhone Review & Send → Field Time/Receipts/Photos → QBO export/reconciliation).
4. **Existing Approved Platform Workstreams (Open PRs to Triage/Complete):**
   - **PILOT-003 (`PR #34` backend + `PR #33` UI):** Rebase/verify feature-flagged `/pilot` on Practice and complete independent verification before enabling.
   - **Button Standard (`PR #36`):** Confirm DS V1 compliance via independent verification or close if superseded.
   - **FG-042 Cal Voice Commands (`PR #18`):** Confirm whether still required for V1 or defer/close.
5. **2027 Statutory Payroll Rates & Living Project P&L:** Update CRA/WSIB statutory rates for Jan 1, 2027 (`app/services/payroll_statutory.py`) and complete Living Project P&L actual-cost rollup for Brayman jobs.
