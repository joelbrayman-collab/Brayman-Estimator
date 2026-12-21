# CALIBRAYT AI — OWNER DIRECTIVE V2-001
## Comprehensive Platform Reconnaissance, V2 Development Plan & Founding Contractor Readiness Report

**Prepared by:** Devin — Technical Architect and Execution Lead  
**Submitted to:** Owner (Joel Brayman)  
**Date:** December 20, 2026  
**Authority:** Assessment and planning only — zero code, schema, PR, or deployment mutations performed  
**Companion Deliverables in Package:**
- `01-Executive-Reconnaissance-Report.md` (this document: Deliverables 1, 2, 6, 7, 8, 9, 10, 11, 12, 13, 14 + §21 Conclusions)
- `02-Master-Feature-Function-Register.csv` (Deliverable 3: 110 individually numbered V2 requirements across WS-01..WS-13 with all 19 mandatory fields)
- `03-Founding-Contractor-Readiness-Package.md` (Deliverables 4 & 5: `FC-001`..`FC-035` Day-One Register + 4 Individual Contractor Assessments)

---

# Deliverable 1 — Executive Reconnaissance Report & §21 Executive Conclusions

## Executive Verdict: **DO NOT INVITE EXTERNAL FOUNDING CONTRACTORS YET**

CalibraytAI has an **impressive, deeply engineered General Contracting V1 core** (245 SQLAlchemy models, 695 Flask routes across 80 route files, 94 linear Alembic migrations, 389 test files with 4,116 AST-verified test functions, Design Standard V1 applied across 305 UI pages, native CaliSIGN e-signatures, loaded labour costing, and mobile Field Crew pages).

**However, it is currently a single-tenant, General Contracting platform running on a $7/month Render Starter instance with a 1 GB local-disk SQLite file and zero automated backups.** Inviting Matt Lee (Leeside Electrical), Terry (Terry's Plumbing), or Marc Boulion (Solid Steel Management) today would expose them to missing service-call workflows, hardcoded Brayman branding, single-tenant email/CC leaks, unmerged security fixes, and unacceptable data-loss risk.

The good news: **we do not need to rebuild.** Roughly **76% of intended V2 capabilities already exist in full (41%) or partial (35%) form**. Closing the Group A onboarding blockers requires **~68.0 AI-assisted engineering-days (~$8,160 CAD direct AI-assisted build cost; ~$10,000 CAD all-in cash including cloud/staging/legal)** across **8–10 calendar weeks** of parallel execution.

---

## Direct Answers to the 12 Mandatory Executive Conclusions (Directive §21)

1. **What is the actual current state of Calibrayt?**  
   A mature, functional **single-tenant General Contracting V1 platform** live on Render Production (`cd492f20`, PR #66; `main` at `3a63dc25`, PR #67). Strongest in GC estimating, construction calculators, proposals, CaliSIGN contracts/change orders, scheduling, mobile Field time/receipts, and documents. Weakest in multi-tenant isolation/operations, service-call workflows, trade configurability, live QBO verification, and commercial SaaS infrastructure.

2. **How much of the intended V2 functionality already exists?**  
   Across **110 requirements** mapped in `02-Master-Feature-Function-Register.csv`: **45 (41%) `IMPLEMENTED`** (need multi-company/independent verification), **39 (35%) `PARTIAL`**, **24 (22%) `NEW`**, **1 (1%) `IN DEVELOPMENT`** (PILOT-003, open PRs #33/#34), **1 (1%) `DEFECTIVE`** (Production SQLite/backup/monitoring reliability), and **0 (0%) `VERIFIED`** for multi-company commercial use.

3. **How close are we to onboarding Matt, Terry, and Marc?**  
   **8–10 calendar weeks away** from a credible, independent-operation Founding Contractor Readiness Gate (assuming 2–3 parallel AI-assisted engineering tracks and prompt Owner decisions). Brayman Construction is ~85% ready internally; Solid Steel Management is ~55% ready (pending operating-model confirmation); Leeside Electrical is ~40% ready; Terry's Plumbing is ~35% ready.

4. **What specifically prevents us from onboarding them today?**  
   Six hard blockers:
   - **Infrastructure & Reliability (`FC-031`):** Production runs on Render Starter (`0.5c-512mb`) with a **1 GB local-disk SQLite file**, no `healthCheckPath`, no Sentry/uptime alerting, and manual backups last logged Oct 2026.
   - **Security & Multi-Tenant Isolation (`FC-030`):** Security audit **PR #19** (`fix/audit-20261211`) is **still unmerged**; Python 3.9.6 leaves **64 dependency CVEs**; 82/245 models lack `organization_id` (including Supplier Portal & Plan Intelligence); 21 route files use direct `.get()`; single-tenant env vars (`OUTGOING_DOCUMENT_CC`, `CO_TEXT_GROUP_NUMBERS`, `CO_SIGNING_ALERT_EMAILS`) would leak across companies; hardcoded Brayman strings remain in CaliSIGN, proposals, and mobile CO review.
   - **No Service-Based Workflow (`FC-011`, `FC-006`, `FC-005`):** Zero `ServiceWorkOrder`, Emergency Dispatch, Quick Quote (<5 min), or Flat-Rate/T&M Service Pricebook code exists — blocking Leeside Electrical and Terry's Plumbing completely.
   - **No Multi-Company Provisioning or Trade Profiles (`FC-001`, `FC-002`, `FC-033`):** No UI to create an independent company or configure Electrical/Plumbing/Steel trade profiles without developer intervention.
   - **Financial & QBO Gaps (`FC-019`, `FC-020`, `FC-021`, `FC-022`, `FC-023`):** Live QBO OAuth/API is **OFF on Production and never tested against Intuit sandbox**; no branded Invoice PDF email send or direct payment recording UI; Living Project P&L Gate 2 (live job gross profit) is unbuilt; 2027 CRA payroll rates are needed by Jan 1, 2027.
   - **PILOT Unmerged (`FC-029`):** Only `GET /cal/find` is live on `main`; conversational PILOT-003 (PRs #33/#34) is open/unmerged and needs tenant-isolation verification and per-org AI spend caps.

5. **What is the minimum development required to remove those blockers?**  
   **Group A (81 register items, 68.0 AI-assisted engineering-days)** organized into 5 focused tracks: (1) Security, Python 3.11, PostgreSQL + S3 + Backups/Monitoring, Tenant Isolation; (2) Multi-Company Setup, Super-Admin, Trade Profiles, Branding De-hardcoding, Data Import/Export; (3) Service Work Orders, Emergency Dispatch, Quick Quote, Pricebooks, Multi-Contact/Location; (4) Invoicing PDF/Field, Payment Recording, Living Job Profitability, Live QBO Sandbox Verification, 2027 CRA Rates; (5) PILOT-003 Merge + Tenant Isolation + Training/Support SOP + E2E Verification (Scenarios A–H).

6. **What trade-specific configurations and content are required?**  
   One standardized codebase with **Trade Profiles** (`GC`, `Electrical`, `Plumbing`, `Steel`) configuring visible calculators, starter pricebooks, assemblies, estimate/contract/warranty templates, labour activities, WSIB class defaults, and safety/inspection checklists. **No separate apps or customer branches.** Trade content creation is ~6–8 days of structured configuration data (not custom code).

7. **What can safely be refined during their six-month complimentary period?**  
   **Group B (26 items, 27.5 AI-assisted days):** Stripe automated subscription billing (ready by Month 4 before Month 6 conversion), van/shop inventory, recurring maintenance jobs & invoices, interactive Gantt scheduling, dedicated Electrical/Plumbing/Steel calculation engines (after interviews), expanded Customer Portal (selections/allowances), online card/EFT invoice payments, SMS arrival texts, offline mobile queue, and predictive AI analytics.

8. **What will it cost to reach onboarding readiness?**  
   - **Direct cash expenditure (AI-assisted engineering + infra):** **~$10,000 CAD** ($8,160 CAD direct Devin/Cursor/Claude/API build cost for 68.0 AI-assisted days + ~$1,840 CAD for staging/Postgres/S3/Intuit/legal template review during build).
   - *(Equivalent traditional agency replacement value for 192 human-equivalent days: ~$96,000 CAD — AI-assisted execution saves ~90%.)*

9. **What is the earliest credible onboarding date?**  
   **March 1–15, 2027** (assuming Owner approval in late December 2026 / early January 2027, 8–10 weeks of disciplined parallel Group A execution + 1 week independent Cursor & Owner readiness gate). Recommend staggered onboarding: **Brayman migration first (late Feb 2027) → Matt & Terry (early March 2027) → Marc (mid-March 2027, post-operating-model confirmation)**.

10. **Can the completed platform support 75–80 contractors without creating a substantial administrative burden?**  
    **Yes — ONLY if** we execute the low-maintenance SaaS architecture: Managed PostgreSQL + S3, automated backups/alerting, self-service CSV import + guided onboarding, PILOT first-line support, Stripe automated billing, hard per-org AI caps, and a fractional support contractor (~10–15 hrs/wk) added above 35–40 customers. Without those guardrails, support would overwhelm the Owner by ~15–20 contractors.

11. **Is the Owner's $15,000 CAD monthly operating profit objective commercially achievable under the proposed operating model?**  
    **Yes.** At **80 contractors** (60% small @ $249 / 40% medium @ $399 → **$309 CAD blended ARPU**): Monthly Revenue = **$24,720 CAD**, Total OpEx = **~$7,021 CAD** (under the $8,000 CAD target, including $2,000/mo fractional support so Owner stays ≤10 hrs/wk), yielding **~$17,699 CAD/mo operating profit ($212,388 CAD/year)** before tax. Even at 75 contractors, operating profit is **~$16,280 CAD/mo**.

12. **What decisions or approvals are required from the Owner?**  
    See **Owner Decision Checklist** at the end of this report (7 concrete decisions: Group A scope & ~$10k build budget, PostgreSQL/S3 hosting upgrade, Python 3.11 + PR #19 merge, Intuit Developer QBO app registration, PIPEDA/Canadian region preference, Solid Steel/Leeside/Terry interview timing, and staggered onboarding order).

---

# Deliverable 2 — Authoritative Current Platform Baseline (Directive §4)

Every item below was verified directly against `/home/ubuntu/repos/Brayman-Estimator`, GitHub PRs, and live Render API inspection on **December 20, 2026**.

| Baseline Area | Verified Current State (Evidence-Backed) |
|---|---|
| **Main repository & branches** | `joelbrayman-collab/Brayman-Estimator`, `main` @ `3a63dc25` (PR #67, Dec 20, 2026). Working tree clean. 140+ stale remote branches exist (preservation cleanup pending). |
| **Practice & Production deployments** | **Production** (`Calibryatai`, `srv-dar95mh42hec73df4rug`): Render Starter `0.5c-512mb`, **1 GB persistent disk** (`/opt/render/project/src/instance`), Virginia, `autoDeploy: no`, **no `healthCheckPath`**, live @ `cd492f20` (PR #66, HTTP 200 in 0.16s — 1 PR behind `main`). **Practice** (`calibraytai-training-preview`, `srv-dbce6bjbc2fs73c61akg`): Render **`free`** plan, **no disk**, live @ `2377c532` (PR #64, timed out >10s due to free-tier cold sleep — 3 PRs behind `main`). **Training Centre** (`https://training.calibraytai.com`, HostPapa): HTTP 200 in 0.39s. |
| **Outstanding Pull Requests (5 open)** | **#19** `fix/audit-20261211` (Security audit fixes F-1 partial, F-2, F-3, F-4, F-8 — **UNMERGED**); **#33** `cursor/pilot-ui-calibrayt-20261215` (PILOT `/pilot` UI); **#34** `claude/pilot-calibraytai-backend` (PILOT backend + migration `e4c7d0f3a6b8`); **#36** `claude/button-standard`; **#18** `feature/cal-voice-commands`. |
| **Database & migrations** | **SQLite** in Production (`instance/brayman_estimator.db`). **245 SQLAlchemy models** (163 with `organization_id`, **82 without**). **94 Alembic migrations**, single linear head: `d3b6c9e2f5a7` (`fg042_m2_project_baseline.py`). `psycopg2-binary==2.9.12` is already pinned in `requirements.txt`. |
| **Existing approved workstreams** | Living Project P&L Gate 1 (FG-042 M1–M3) is on `main`; **Gate 2 (S3–S7) not built**. PILOT-003 is in open PRs #33/#34. Design Standard V1 Directive 003 is merged & live (pending independent Cursor IV). |
| **Defects & technical debt** | (1) Python **3.9.6** (`.python-version`) blocks upgrading **64 dependency CVEs** (59 Pillow); (2) PR #19 security fixes unmerged; (3) `docs/session-handoff.md` stale (last updated Dec 16, PR #39; 28 PRs merged since); (4) Hardcoded Brayman strings & single-tenant env vars (`OUTGOING_DOCUMENT_CC`, `CO_TEXT_GROUP_NUMBERS`, `CO_SIGNING_ALERT_EMAILS`); (5) `payroll_statutory.py` has 2026 CRA rates only (2027 needed Jan 1). |
| **Approved UI/UX Design Standard** | Design Standard V1 implemented across **305 HTML page routes** (`29` approved protected exceptions, `0` out-of-standard; `709` total live Flask rules). Preserved untouched; no redesign authorized. |
| **Construction calculation engines** | 7 built-in routes (`wall-form`, `wall-framing`, `roofing`, `siding`, `drywall`, `flooring`, `footing`) + `concrete-slab-1.0.0`, `stair-ontario-residential-v1`, `employment-vs-entrepreneurship`, `deck_takeoff`, `icf_quantity`. **100% GC/Carpentry/Concrete; zero Electrical, Plumbing, or Steel engines.** |
| **Estimating architecture** | Full `Estimate` → `EstimateVersion` → `EstimateSection` → `EstimateLineItem` + `PricingEngine` (65 KB) + `GuidedEstimating` (78 KB) + `Assemblies` + `CostItem` + Excel/TES import. **Missing:** Quick Quote (<5 min), Flat-rate service pricebook, user-saved Estimate Templates. |
| **Labour costing & productivity** | Strong: `LabourEngine` (76 KB) + immutable `CostProfile` LLR (`labour_cost_profile.py`) + 2026 CRA CPP/CPP2/EI/WSIB (`payroll_statutory.py`). Needs 2027 rates & non-GC trade activities. |
| **Material & supplier management** | `CanonicalMaterial`, `SupplierCatalogue`, `SupplierHub` POs, CaliSIGN supplier signing (FG-041), `FieldReceipt`, `DirectCostActual`. **Gap:** Supplier tables lack `organization_id`. |
| **Office & Field environments** | Dedicated `/field` blueprint (28 pages), `FIELD_ONLY` wall in `app/__init__.py`, 44px touch targets (`field-ds.css`), time entry, receipts, photos, material requests, Site Plans PWA. **Gap:** No Service Work Order cards or on-site invoicing/signature. |
| **Calibrayt PILOT integration** | Only read-only `GET /cal/find` (Find-It navigation search) is live on `main`. Full conversational PILOT-003 (PRs #33/#34) is **unmerged**, requires private `pilot-core 0.2.0` wheel, and lacks verified multi-tenant isolation & per-org spend caps. |
| **Training Centre** | Live (`app/training/`, 14 modules, 68 tests) on HostPapa & Practice. 100% GC/Brayman content; needs Service/Quick Quote/trade quick-start guides. |
| **Financial management** | `CustomerInvoice` (`INV-YYYY-NNNN`) + QBO CSV export/reconcile live. **Missing:** Branded invoice PDF email, direct payment recording, AR aging, service-call invoicing, Living Project P&L Gate 2, company profitability report. |
| **Third-party integrations** | **Postmark email:** LIVE on Production. **QuickBooks Online / Time API:** Coded (46 KB + 35 KB), **OFF on Production, NEVER tested against real Intuit sandbox**. **Twilio SMS:** Coded, **OFF on Production**. **OpenAI:** Env vars set, global cap only. **Stripe:** Not implemented. |
| **Automated test coverage** | **389 test files, 4,116 `test_*` functions** (AST-counted on `main`). PR #48 achieved 0 failures on `main`; PR #19 fixes `test_dependency_pins.py`. *(Note: Devin VM blueprint currently only installs `/home/ubuntu/venvs/pmc`, not a Brayman-Estimator venv.)* |
| **Auth & authorization** | Flask-Login + PBKDF2-SHA256 + `credentials_epoch` + CSRF + `Secure/HttpOnly/Lax` cookies + `COMPANY_MANAGEMENT`/`PROJECT_PERFORMANCE`/`FIELD_ONLY` domains. **Missing:** MFA (TOTP), role presets UI, `SENSITIVE_FINANCIAL` domain. |
| **Multi-company architecture** | `get_current_organization_id()` fails closed on HTTP (good), but **82/245 models lack `organization_id`**, 21 route files use direct `.get()`, 2 routes reference `ORG-001`, global env vars leak across orgs, and **no UI exists to create a 2nd company**. |
| **Monitoring, backups & recovery** | **DEFECTIVE for commercial multi-tenant use:** Single SQLite file on 1 GB Render disk, manual Mac backups (last logged Oct 2026), no `healthCheckPath`, no Sentry/APM, no automated uptime alerting. |

---

# Deliverable 6 — Technical & Commercial Gap Register (Reported vs. Actual Discrepancies)

| Gap ID | Discrepancy / Risk | Reported / Assumed | Actual Verified State | Severity |
|---|---|---|---|---|
| **GAP-01** | Production DB & Backups | Assumed production-ready for customers | Single SQLite file on 1 GB Render Starter disk (`0.5c-512mb`); manual backups last logged Oct 2026; no monitoring/healthcheck | **Critical** |
| **GAP-02** | Security Audit & Python Runtime | Audit completed Dec 11, 2026 | **PR #19 still OPEN/UNMERGED**; Python 3.9.6 leaves 64 dependency CVEs; zero MFA | **Critical** |
| **GAP-03** | Multi-Tenant Data & Config Leakage | `organization_id` on core tables | 82 models lack `organization_id` (incl. Supplier Portal & Plan Intelligence); global env vars (`OUTGOING_DOCUMENT_CC`, `CO_TEXT_GROUP_NUMBERS`, `CO_SIGNING_ALERT_EMAILS`) & hardcoded Brayman strings leak across tenants | **Critical** |
| **GAP-04** | Service-Based Workflow Absent | Directive requires dual Project + Service workflows | **0 lines of code** for Service Work Orders, Emergency Dispatch, Quick Quotes, Flat-Rate Pricebooks, or Field Service Invoicing | **Critical** |
| **GAP-05** | QuickBooks Online Live Verification | QBO API connector coded (Magnificent Seven) | **OFF on Production** (0 `QBO_*` env vars); `sandbox_check.py` explicitly states *"NEVER run against Intuit sandbox"*; live Invoice API push not wired | **Critical** |
| **GAP-06** | Calibrayt PILOT Live Status | PILOT-003 built in Dec 2026 | **PRs #33 & #34 still OPEN/UNMERGED**; only `GET /cal/find` is on `main`; tenant isolation & per-org AI caps unverified | **High** |
| **GAP-07** | Living Project P&L / Job Profitability | Gate 1 (FG-042) merged | **Gate 2 unbuilt**; `monitor.py` has no forecast-final GM, no committed PO rollup, no CO cost delta, no company P&L | **High** |
| **GAP-08** | Trade Configurability | One platform for multiple trades | Zero `TradeProfile` layer; 100% GC calculators, templates, and training content | **High** |
| **GAP-09** | Commercial SaaS Admin & Billing | Subscription SaaS business | Zero Super-Admin tenant console, trial tracker, usage dashboard, CSV importers, or Stripe billing | **High** |
| **GAP-10** | Governance / Doc Drift | `docs/session-handoff.md` authoritative | Last updated Dec 16 (PR #39); 28 PRs (#40–#67) merged since without handoff sync; 2027 CRA payroll rates due Jan 1 | **Medium** |

---

# Deliverable 7 — Prioritized V2 Development Roadmap (Groups A / B / C)

## Group A — Founding Contractor Ready (Mandatory Before Inviting Matt, Terry, Marc)
*81 register items | **68.0 AI-assisted engineering-days** | **~$8,160 CAD** direct build cost (~$10,000 CAD all-in cash) | **8–10 calendar weeks***

| Phase | Weeks | Workstream Focus | Key Deliverables |
|---|---|---|---|
| **Phase A1: Security, Infra & Multi-Tenant Foundation** | Wk 1–3 | WS-13, WS-01 | Merge PR #19; upgrade Python 3.9→3.11 (close 64 CVEs); migrate Production SQLite → Managed PostgreSQL + S3/R2 storage + `/healthz` + Sentry + UptimeRobot + DR drill; audit & fix all 21 `.get()` routes + Supplier/Plan Intelligence tenant scoping; move env vars (`OUTGOING_DOCUMENT_CC`, alerts, reminders, SMS) to per-org DB config; purge all hardcoded Brayman strings; add Admin TOTP MFA. |
| **Phase A2: Company Onboarding, Super-Admin & Trade Profiles** | Wk 2–4 *(parallel)* | WS-01, WS-13, WS-02 | Super-Admin console (create/manage orgs, 6-mo trial dates, usage table); Invite-Link Onboarding Wizard (<60 min setup); `TradeProfile` + multi-trade M2M model (GC, Electrical, Plumbing, Steel); `ClientContact` (multi-contact) + `ClientLocation` (multi-property); CSV import wizard (Customers, Pricebook, Suppliers) + Full Company Export ZIP; PIPEDA Privacy/Terms acceptance. |
| **Phase A3: Service Workflow, Quick Quotes & Trade Content** | Wk 3–6 *(parallel)* | WS-05, WS-03, WS-06, WS-11 | `ServiceWorkOrder` full lifecycle + Daily Emergency Dispatch Board; 1-screen Quick Quote (<5 min) + 1-click convert; Trade Pricebook (flat-rate & T&M) + "Save as Estimate Template"; Mobile Field Today service-call cards + on-device touch signature + <1 min time/parts entry; Safety/Inspection Checklists; Warranty Register; starter Electrical, Plumbing, Steel pricebooks/assemblies/templates. |
| **Phase A4: Financial Integrity, Invoicing, Profitability & Live QBO** | Wk 5–8 *(parallel)* | WS-08, WS-04, WS-12 | Branded Invoice PDF + email send + <2 min Service Call invoicing; Record Payment UI + AR Aging; Living Job Profitability rollup (Projects + Service Calls + CO internal cost + committed POs + Company P&L); Actionable Owner Dashboard KPIs; 2027 CRA statutory payroll rates; **Live Intuit QBO Sandbox & Production verification** (customers, jobs, invoices, receipts, payments). |
| **Phase A5: PILOT Merge, Training, Support & Readiness Gate** | Wk 7–10 | WS-12, WS-13 | Review, tenant-audit, merge PR #34 & PR #33 (PILOT-003) + per-org AI spend caps; in-app Help/Feedback widget + 1-page Support SOP; Service/Quick Quote/Mobile/Invoicing quick-start training guides; **Independent Cursor verification of Scenarios A–H** & 13-point Readiness Gate. |

## Group B — Six-Month Founding Contractor Refinement (Post-Onboarding)
*26 register items | **27.5 AI-assisted engineering-days** | **~$3,300 CAD***
- **Month 1–2:** Usability & workflow refinements from live Matt/Terry/Marc feedback; basic van/shop inventory; recurring maintenance jobs & recurring invoices; employee time-off availability; SMS appointment/arrival notices (Twilio).
- **Month 3–4:** **Stripe automated subscription billing** (mandatory before Month 6 conversion); online customer invoice payments (card/EFT); dedicated Electrical/Plumbing/Steel calculation helpers (scoped from interviews); equipment hourly costing rates; Ontario 10% holdback option if needed.
- **Month 5–6:** Expanded Customer Portal (unified hub + selections/allowances); interactive Gantt scheduling; offline mobile sync queue; subcontractor work orders/bid tracker; automated weekly business summaries & predictive margin alerts; advanced drawing takeoff.

## Group C — Future Development (Explicitly Deferred)
*3 register items | **3.0 AI-assisted days** | **~$360 CAD***
- Website lead-capture embed forms, automated Google review requests, RFIs/submittals/drawing markup.
- **Explicitly Prohibited (Directive §13):** Enterprise ERP, standalone accounting, standalone payroll, CAD/BIM modelling, unnecessary native mobile apps, customer-specific code branches.

---

# Deliverable 8 — Critical Path & Dependency Assessment

```
[A1: PR #19 + Py 3.11 + Managed Postgres + S3 + Tenant Isolation Audit]  (Wk 1-3)
        │
        ├──► [A2: Org Settings DB + Super-Admin + Trade Profiles + Multi-Contact/Location] (Wk 2-4)
        │           │
        │           ├──► [A3: Service Work Orders + Quick Quote + Pricebooks + Field Mobile] (Wk 3-6)
        │           │           │
        │           │           └──► [A4: Field/PDF Invoicing + Living Job P&L + Live QBO Sandbox] (Wk 5-8)
        │           │                       │
        └──► [A5a: PILOT-003 Merge + Tenant Isolation + Per-Org AI Caps] (Wk 7-8)
                                            │
                                            ▼
                    [A5b: Independent Cursor Verification — Scenarios A–H & Gate] (Wk 9-10)
```

- **Longest Critical Path:** `A1 (Postgres/Tenant Isolation) → A2 (Trade Profiles & Multi-Location) → A3 (Service Work Orders & Pricebooks) → A4 (Invoicing, Job P&L & Live QBO) → A5b (Scenarios A–H Gate)` = **9–10 weeks**.
- **External Owner-Gated Dependencies (start in Week 1 to avoid stalls):**
  1. Register Intuit Developer Production App for QBO OAuth (`FC-020`).
  2. Provision Render Managed PostgreSQL + Cloudflare R2 / AWS S3 bucket + Sentry account (`FC-031`).
  3. Confirm Canadian PIPEDA Privacy Policy & Founding Contractor 6-month agreement terms (`WS-13`).
  4. Conduct informal 20–30 min interviews with Matt, Terry, and Marc before finalizing trade starter pricebooks (especially Marc's Solid Steel operating model).

---

# Deliverable 9 — Development Effort & Cost Assessment

| Release Group | Items | AI-Assisted Eng-Days | Direct AI-Assisted Build Cost (CAD @ $120/d) | External / Infra / Ops Setup (CAD) | Total Cash Cost (CAD) | Traditional Agency Equivalent |
|---|---:|---:|---:|---:|---:|---:|
| **Group A (Onboarding Ready)** | 81 | 68.0 days | $8,160 | ~$1,840 *(staging DB/S3, Intuit/Sentry, legal review)* | **~$10,000** | ~$96,000 |
| **Group B (6-Mo Refinement)** | 26 | 27.5 days | $3,300 | ~$500 *(Stripe/Twilio test)* | **~$3,800** | ~$38,750 |
| **Group C (Future)** | 3 | 3.0 days | $360 | $0 | **~$360** | ~$4,750 |
| **Total V2 Program** | **110** | **98.5 days** | **$11,820** | **~$2,340** | **~$14,160** | **~$139,500** |

*Basis:* $120 CAD per AI-assisted engineering-day reflects direct Devin ACUs + Cursor/Claude/OpenAI API consumption across parallel tracks. Owner's own strategic review time (5–10 hrs/wk) is unbilled. **Zero rebuilding of existing V1 modules.**

---

# Deliverable 10 — Operating Cost & Scalability Assessment

## Commercial Economics Model (5 to 80 Contractors — CAD / Month)

**Assumptions:**
- **Pricing Mix:** 60% Small ($249 CAD/mo) + 40% Medium ($399 CAD/mo) = **$309 CAD blended ARPU**. *(At 100% Small = $249 CAD/mo floor.)*
- **Variable Costs per Contractor:** AI consumption **$12/mo avg** (hard-capped per org at $20/mo) + Email/SMS/Storage **$4/mo** + Stripe processing (2.9% + $0.30) **$9.26/mo** = **$25.26/contractor/mo**.
- **Fractional Support Buffer:** Added at 50 contractors ($1,000/mo) and 80 contractors ($2,000/mo, ~10–15 hrs/wk) so **Owner involvement stays ≤10 hrs/week**.

| Metric (CAD / Month) | 5 Contractors *(Trial / Paid)* | 15 Contractors | 30 Contractors | 50 Contractors | 80 Contractors |
|---|---:|---:|---:|---:|---:|
| **Gross Revenue ($309 blended ARPU)** | $0 *(trial)* / $1,545 | $4,635 | $9,270 | $15,450 | **$24,720** |
| **Fixed — Hosting & Compute (Render Web + Worker + Practice)** | $160 | $160 | $350 | $350 | $550 |
| **Fixed — Managed PostgreSQL + Backups + S3/R2 Base** | $80 | $80 | $180 | $180 | $320 |
| **Fixed — Monitoring, Sentry, Uptime, Domain** | $75 | $75 | $95 | $95 | $120 |
| **Fixed — AI Dev & Maintenance Tools (Devin/Cursor/Claude)** | $900 | $900 | $900 | $1,050 | $1,200 |
| **Fixed — Tech E&O/Cyber Insurance, Accounting, Base Comms** | $610 | $610 | $610 | $710 | $810 |
| **Total Fixed Costs** | **$1,825** | **$1,825** | **$2,135** | **$2,385** | **$3,000** |
| **Variable — AI ($12) + Email/SMS/S3 ($4) + Stripe ($9.26)** | $126 | $379 | $758 | $1,263 | $2,021 |
| **Variable — Fractional Support Contractor (keeps Owner ≤10h/wk)** | $0 | $0 | $0 | $1,000 | $2,000 |
| **Total Monthly Operating Expenditure** | **$1,951** | **$2,204** | **$2,893** | **$4,648** | **$7,021** |
| **Monthly Operating Profit (Pre-Tax)** | **-$1,951** *(trial)* / **-$406** | **+$2,431** | **+$6,377** | **+$10,802** | **+$17,699** |
| **Annualized Operating Profit (Pre-Tax)** | — | $29,172 | $76,524 | $129,624 | **$212,388** |
| **Estimated Support Workload (hrs/mo @ 15 min/cust)** | 1.3 hrs | 3.8 hrs | 7.5 hrs | 12.5 hrs | 20.0 hrs |
| **Estimated Owner Involvement (hrs/wk)** | 3–5 hrs | 4–6 hrs | 6–8 hrs | 6–8 hrs *(w/ support)* | **6–9 hrs** *(w/ support)* |

## Validation of Commercial Objectives
- **Target $15,000 CAD/mo operating profit ($180,000/yr):** **ACHIEVABLE.** Reached at **~69 contractors** (blended $309 ARPU), and exceeded at **75 contractors ($16,280/mo)** and **80 contractors ($17,699/mo)** with OpEx at **$7,021/mo** (under the $8,000 target).
- **Sensitivity check (100% Small @ $249/mo):** At 80 contractors, Revenue = $19,920 − OpEx $6,881 = **$13,039/mo** (short by ~$2k/mo). Therefore, achieving **≥35–40% Medium ($399) mix** OR pricing Small at **$279/mo** protects the $15,000/mo profit floor.
- **Break-even point:** **~7 paying contractors** covers all fixed & variable operating costs.
- **Automation levers to keep Owner ≤10 hrs/wk:** (1) Per-org AI spend caps; (2) PILOT first-line in-app help deflecting >60% of "how do I?" tickets; (3) Self-service CSV import + guided onboarding wizard; (4) Stripe automated billing/dunning; (5) Automated Sentry + uptime alerting.

---

# Deliverable 11 — Founding Contractor Onboarding Plan

## Trade Profiles Architecture: Configuration vs. Platform Development
- **Platform Development (one-time, standardized):** `TradeProfile` & `org_trade_profiles` M2M model, feature/calculator visibility flags, Pricebook (flat-rate & T&M), Service Work Order workflow, per-org Contract/Estimate Template storage, per-org Checklist templates.
- **Configuration & Trade Content (data, zero code branches):** Starter material/service pricebooks, trade assemblies, estimate/contract/warranty templates, labour activity lists, WSIB class defaults, safety/inspection checklists for GC, Electrical, Plumbing, and Steel.

## Staggered Onboarding Sequence (Post-Readiness Gate)
1. **Week 0 (Late Feb 2027) — Brayman Construction (Internal Cutover):** Migrate Production SQLite → Managed PostgreSQL + S3; verify zero data loss; connect live QBO; run 1 full live week on V2.
2. **Week 1 (Early Mar 2027) — Leeside Electrical (Matt Lee):** 60-min assisted setup (company branding, Electrical Trade Profile, crew LLR, CSV import of customers & starter pricebook, QBO OAuth) + 20-min tech phone walkthrough.
3. **Week 2 (Mid Mar 2027) — Terry's Plumbing (Terry):** 60-min assisted setup (Plumbing Trade Profile, emergency dispatch, flat-rate/T&M pricebook, customer/property CSV import, QBO OAuth) + 20-min plumber mobile walkthrough.
4. **Week 3 (Late Mar 2027) — Solid Steel Management (Marc Boulion):** Confirm operating model via interview first; 60-min assisted setup (Steel Trade Profile, GC client contacts, estimate template, Site Plans, QBO OAuth) + 20-min crew walkthrough.

*Every founding contractor signs a concise 1-page Founding Contractor Agreement confirming: 6 months complimentary access, agreed post-trial monthly subscription ($249 or $399 CAD), no obligation to continue, and monthly 20-min feedback check-ins.*

---

# Deliverable 12 — Six-Month Founding Contractor Refinement Program

| Month | Operational Focus | Key Activities & Gates |
|---|---|---|
| **Month 1** | Assisted Adoption & Friction Removal | Weekly 15-min check-ins; monitor adoption dashboard (logins, quotes, work orders, invoices, time); resolve any workflow friction or bugs within 48 hrs; refine trade starter pricebooks. |
| **Month 2** | Real-World Workflow Calibration | Review time-entry (<1 min), quick-quote (<5 min), and invoicing (<2 min) usability targets against actual usage; deliver top-voted Group B workflow wins (van stock, recurring jobs, SMS). |
| **Month 3** | Mid-Program Commercial Review | Formal monthly feedback review with Matt, Terry, Marc; validate job profitability & QBO reconciliation accuracy; scope trade-specific calculation helpers if genuinely needed. |
| **Month 4** | Commercial Billing & Scale Readiness | Deploy **Stripe automated subscription billing** & trial-to-paid conversion flow; deploy online customer invoice payments & expanded customer portal. |
| **Month 5** | Independent Operation Proof | Reduce Owner touchpoints to <15 min/contractor/mo; verify support SOP & PILOT self-help deflection; prepare conversion notices for Month 6. |
| **Month 6** | Commercial Readiness & Conversion | Deliver ROI summary to each contractor (hours saved, jobs invoiced, margins tracked); convert founding contractors to agreed paid subscriptions; open broader commercial acquisition. |

**Mandatory 5-Point Governance Gate for Every Customer Feature Request (Directive §16):**
Before approving any founding contractor request, score 1–5 on: (1) Value to broader 1–20 employee contractor market; (2) Impact on retention; (3) Dev & maintenance cost; (4) Impact on platform complexity; (5) Impact on ongoing support load. Reject or generalize anything that would create customer-specific code.

---

# Deliverable 13 — Owner Interview Questionnaire (20–30 Min Informal Conversation)

*Designed for relaxed, practical conversations with **Matt Lee (Leeside Electrical)**, **Terry (Terry's Plumbing)**, and **Marc Boulion (Solid Steel Management)**. Items marked **[SCOPE-CRITICAL]** directly determine Day-One onboarding configuration.*

1. **Company & Crew:** How many people work in the business (office vs field techs/crews, trucks/vans)?
2. **Work Mix [SCOPE-CRITICAL]:** Roughly what % of your work is quick service calls / repairs vs quoted installations vs larger multi-week projects? What are your typical job dollar values?
3. **Operating Model (especially Marc / Solid Steel) [SCOPE-CRITICAL]:** Walk me through a typical job from first call to final cheque — e.g. for steel, do you fabricate in a shop, erect on site, supply/broker, or manage packages?
4. **Estimating & Pricing [SCOPE-CRITICAL]:** How do you quote today (spreadsheets, flat-rate pricebook, T&M, per-ton/per-device)? What takes the most time?
5. **Scheduling & Dispatch [SCOPE-CRITICAL]:** How do you assign crews each morning and handle emergency same-day calls?
6. **Field & Mobile:** What do your techs/crew actually need on their phones (daily schedule, time entry, parts used, photos, safety/inspection checklists, on-site customer signature/invoicing)?
7. **Materials & Suppliers:** Who are your main suppliers? Do you issue formal POs or just pick up on account and match receipts/invoices? Do you track van/shop stock?
8. **Invoicing, Holdbacks & Payments [SCOPE-CRITICAL]:** Do you invoice on-site, at job completion, or via progress draws? Do you deal with 10% holdbacks? How do customers pay (e-transfer, cheque, card)?
9. **Accounting & Current Tools [SCOPE-CRITICAL]:** What accounting & payroll software do you use (**QuickBooks Online**, QuickBooks Desktop, Sage, Xero)? What other software subscriptions are you paying for today?
10. **Data Migration [SCOPE-CRITICAL]:** Where do your customer list and pricing live right now (QBO, Excel, paper) — what would you want imported on Day One?
11. **Biggest Headache & Must-Haves:** What administrative headache steals the most of your evenings/weekends right now, and what single thing would make Calibrayt a no-brainer for your business?

---

# Deliverable 14 — Founding Contractor Readiness Acceptance & Verification Plan

## Verification Governance
- **Devin** builds & self-verifies on Practice (staging Postgres + S3).
- **Cursor** performs **independent verification** (challenging every completion claim, running automated & manual tests across all 8 scenarios).
- **GPT** reviews commercial/product readiness.
- **Owner (Joel)** grants final Readiness Gate approval before any external invitation.

## Mandatory End-to-End Acceptance Scenarios (Directive §8)

| Scenario | Pass Criteria (Must Pass 100% on Staging Postgres with Independent Cursor Sign-Off) |
|---|---|
| **A — Small Service Call** | Phone inquiry → Service Work Order → Urgent Dispatch → Mobile Field execution (labour <1 min + parts + photo + on-device customer signature) → Invoice (<2 min) → Payment recorded → Accurate Job Profitability — **zero construction project created**. |
| **B — Quoted Installation** | Inquiry → Quick Quote (<5 min) → Branded Proposal → CaliSIGN Acceptance → 1-click Job Creation → Material PO → Schedule → Field execution → Final Invoice → Job Profitability — **zero duplicate data entry**. |
| **C — Larger Construction Project** | Detailed Estimate → Contract → Baseline Budget → Schedule → Procurement/PO → Field Time/Receipts → Change Order (mobile review + CaliSIGN) → Revised Contract & Budget auto-updated → Progress Billing → Closeout & Warranty → Final Profitability. |
| **D — Company Onboarding** | Super-Admin invites new company → Contractor completes setup, branding, Trade Profile, employee LLR, CSV customer & pricebook import, and first operational job in **<60 minutes with zero developer intervention**. |
| **E — Multi-Company Security** | 4 independent test companies (GC, Electrical, Plumbing, Steel) live simultaneously. Verify 0 cross-tenant leaks across UI, API, direct ID `.get()` probes, documents/S3, Supplier/Plan tables, emails/CCs, QBO sync, exports, and **PILOT AI retrieval**; verify Field-Only wage/financial isolation & Admin MFA. |
| **F — Financial Integrity** | Penny-exact audit of 2027 LLR/burden, material costing, markup/margin, HST, contract values, CO adjustments, invoices, partial/full payments, **live Intuit QBO sandbox sync** (including duplicate prevention & retry recovery), and job/company profitability. |
| **G — Operational Resilience** | Managed Postgres automated backup verified; **live restore drill** to fresh DB with row/checksum parity; safe zero-downtime Alembic migration rehearsal; `/healthz`, Sentry error capture, and uptime alerting verified; S3 versioning verified. |
| **H — Independent Business Operation** | Simulate a complete 5-day working week for Brayman, Leeside Electrical, Terry's Plumbing, and Solid Steel using representative test data. **Decisive Gate Test:** Zero developer or Owner interventions required. |

## 13-Point Founding Contractor Readiness Gate (Directive §15)
All 13 conditions in Directive §15 must be checked **PASS** with attached evidence (Cursor IV report + DR drill log + Scenario A–H results + QBO sandbox log) before the Owner extends invitations to Matt, Terry, or Marc.

---

# Immediate Owner Decision Checklist (Before Any Implementation Begins)

1. **Approve Group A Scope & Build Budget:** Authorize the 8–10 week Group A roadmap (~68.0 AI-assisted days / ~$10,000 CAD all-in cash) or note any requested exceptions.
2. **Approve Production Infrastructure Upgrade:** Authorize migrating Production from Render Starter SQLite ($7/mo) to Managed PostgreSQL + Cloudflare R2/S3 + Sentry + Uptime monitoring (~$250–$315 CAD/mo fixed infra during early growth).
3. **Authorize Security & Runtime Catch-Up First:** Approve merging PR #19 (`fix/audit-20261211`) and upgrading runtime Python 3.9.6 → 3.11 (closing 64 CVEs) as Sprint 1.
4. **Confirm Intuit Developer Account:** Confirm whether Joel has (or will create) the Intuit Developer app for live QBO OAuth sandbox & production verification (`FC-020`).
5. **Confirm Data Residency Preference:** Keep Render US-East (Virginia) with PIPEDA cross-border disclosure, or move Production to a Canadian region (e.g., AWS `ca-central-1` / Render Canada if available) during the Postgres migration.
6. **Confirm Contractor Interview Timing:** Confirm when Joel wants to run the 20–30 min interviews (especially Marc Boulion / Solid Steel Management) using Deliverable 13 so Trade Profiles & starter pricebooks match reality.
7. **Confirm Staggered Onboarding Order:** Approve `Brayman cutover → Leeside Electrical → Terry's Plumbing → Solid Steel Management`.
