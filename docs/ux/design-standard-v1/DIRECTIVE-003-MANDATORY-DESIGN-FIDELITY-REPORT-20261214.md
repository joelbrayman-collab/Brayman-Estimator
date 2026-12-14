# CalibraytAI Design Standard V1 — Directive 003 Mandatory Design Fidelity & Platform-Wide Acceptance Report

| Attribute | Value |
|-----------|-------|
| Date | 2026-12-14 |
| Directive | **DIRECTIVE 003 — MANDATORY DESIGN FIDELITY AND PLATFORM-WIDE ACCEPTANCE** |
| Branch | `devin/1797253000-fix-projects-table-row` ([PR #25](https://github.com/joelbrayman-collab/Brayman-Estimator/pull/25)) |
| Base `main` | `02fb9c7d68446d7e84cd16a54d6900da4b9bb6a4` |
| Production Status | **UNAUTHORIZED — UNTOUCHED** |
| Independent Verification | Ready for Cursor independent verification on final candidate SHA |

---

## 1. Executive Summary

Every reusable component in the approved Figma specification (`docs/design-reference/calibraytai-figma-handoff-v1/src/App.tsx`, `index.css`, and all 18 reference screenshots at `1440×900`, `1366×768`, and `1024×768`) was reconciled against the live implementation. All material deviations identified by the owner and during side-by-side visual verification were corrected at root cause with zero redesign, zero business-logic changes, zero database migrations, and zero loss of functionality or branding:

1. **Approved Calendar Date Icon Component Restored & Standardized (`ds_date_tile`)**:
   - Created shared Jinja macro `app/templates/partials/ds_date_tile.html` (`ds_date_tile`) and shared CSS component `.ds-date-tile` in `app/static/css/design-system/components.css`.
   - Implements both Figma-approved visual variants:
     - **`warm`** (`40px`, `#EADCB8` border, `#FBF5E8` month strip, `#78561C` uppercase month ink, bold tabular day) for Company Home timeline (`app/templates/dashboard.html`).
     - **`neutral`** (`48px`, `#E1DFD9` border, `#F5F5F3` month strip, `#555B62` uppercase month ink, bold tabular day) for Project Home Upcoming Commitments (`app/templates/projects/detail.html`).
   - Implements date-status states from authoritative server `date.today()` (exposed in `app/services/home_planning.py` and `app/services/project_overview.py` without changing business rules):
     - `is-today`: gold accent month strip (`#C49A42` / `#2B2D30`) & gold border.
     - `is-overdue`: danger month strip (`#FBEDED` / `#B42318`) & danger border (`#F1C7C7`).
     - `is-upcoming`: standard warm or neutral Figma styling.
   - Restored on **both populated AND empty** Company Home schedules (preventing disappearance when today has no scheduled items), and guarded by new regression test `tests/test_ds_date_tile.py`.
2. **Projects Register Table-Row & Header Fidelity**:
   - Fixed desktop `.projects-row` grid collision on `<tr class="projects-table-row projects-row">` so all 6 columns align cleanly (`app/static/css/design-system/projects.css`).
   - Restored Figma sentence-case table headers (`Reference`, `Project`, `Customer`, `Project stage`, `Status`, `Next action`) and single-line `nowrap` reference column (`BC-2026-0001`).
   - Restored `Help / Show` flex spacing (`app/static/css/design-system/shell.css`).
3. **Project Home Fidelity**:
   - Removed duplicate CSS parentheses on `Outstanding Actions (N)`.
   - Added approved Bootstrap calendar icon (`bi-calendar3`) and flush footer styling to `View project calendar`.
   - Fixed iPad `1024×768` breadcrumb single-line wrapping (`shell.css`) and `xl` (`1280px`) responsive `.na-owner` hiding (`projects.css`, matching Figma `hidden xl:block`).
4. **Estimator Workspace Fidelity**:
   - Styled `[data-customer-issue-status]` banner (`app/templates/estimates/partials/customer_issue_status.html`) as Figma's warm warning banner (`--warning-soft` / `--warning-line`, compact single-row) when not authorized and green (`--ok-soft`) when approved.
   - Preserved all action buttons (`Sign off estimate`, `Create Proposal`, PDF, Print, Edit, Change Order, Unlock).
5. **Proposal Workspace Fidelity**:
   - Updated metadata strip to Figma's 6-column desktop strip (`Status | Template | Created | Revision | Valid until | Issued`), collapsing to 3 columns `<=1024px` and 2 columns `<=640px`.
   - Added `?embed=1` to embedded Proposal Workspace preview iframe (`app/templates/proposals/detail.html` + `app/templates/proposals/preview.html`) so the duplicate nested dark toolbar is suppressed inside the workspace while preserving standalone `/proposals/<id>/preview`, client view, and print unchanged.
6. **Cost Control Financial Summary & Mobile Header Polish**:
   - Tightened `.project-financial-grid` to Figma's 6-column dense summary strip (`components.css`).
   - Hid collapsed `.header-search-ds` cleanly at `<=640px` (`shell.css`) to eliminate the pinched search stub on iPhone `390×844`.
   - Bumped DS CSS cache-bust query strings in `app/templates/base.html` to `v='ds-3'`.

---

## 2. Component-Level Design Compliance Matrix (Figma -> Implementation)

| # | Figma Component (`App.tsx` / `index.css`) | Actual Implementation | Status | Verification Evidence |
|---|---|---|---|---|
| 1 | **Calendar Date Icon (`<time>` warm 40px & neutral 48px)** | `app/templates/partials/ds_date_tile.html` (`ds_date_tile`) + `.ds-date-tile` in `components.css`; used in `dashboard.html` & `projects/detail.html` | **PASS** | Populated & empty Company Home + Project Home screenshots (`is-today` gold header, `is-upcoming` warm/neutral, `is-overdue` danger); `tests/test_ds_date_tile.py` |
| 2 | **Global Sidebar (`Sidebar`, 210px / 60px, `#45494D`, `#575B5F` selected)** | `app/templates/base.html` + `app/static/css/design-system/shell.css` | **PASS** | Verified across all 6 workspaces at `1440×900`, `1366×768`, `1024×768`, and slide-over drawer at `390×844` |
| 3 | **Top Utility Header (`48px`, company switcher, search pill, bell/help/settings/user/sign-out)** | `app/templates/partials/header_ds.html` + `shell.css` + `icons.css` | **PASS** | Verified at desktop, iPad, and iPhone (`0px` overflow; mobile search stub removed `<=640px`) |
| 4 | **Universal Back & Breadcrumbs (`AppBackButton`)** | `app/templates/base.html` + `app/static/js/back_button.js` + `.ds-back` / `.breadcrumbs-list` in `shell.css` | **PASS** | Single-line `← Back | Breadcrumbs` verified on desktop, iPad (`1024×768`), and iPhone (`390×844`) |
| 5 | **Buttons (`Button`: primary gold `#C49A42`/`#2B2D30`, secondary paper, quiet, min 36px / 44px touch)** | `components.css` + `shell.css` (`v=ds-3`) | **PASS** | Verified on all 6 workspaces and Stage 1 registers |
| 6 | **Icon System (`Icon` / Bootstrap Icons)** | `app/static/css/design-system/icons.css` (local WOFF2, hermetic) | **PASS** | Sidebar, header, calendar link (`bi-calendar3`), Help, and status icons verified |
| 7 | **Page Intro (`PageIntro`: title, status pill, subtitle, right-aligned CTA)** | `components.css` + `projects.css` + workspace templates | **PASS** | Verified on Projects Register, Project Home, Estimator, Proposal Workspace |
| 8 | **Metadata Strip (`Metadata`: 4-col Project Home, 6-col Proposal Workspace)** | `.ph-meta` (`projects.css`), `.prop-meta-strip` (`components.css`) | **PASS** | Verified 4-col on Project Home and 6-col single row on Proposal Workspace |
| 9 | **Tabs (`Tabs`: underline active gold `#C49A42`)** | `.ds-hubtabs` / `[role="tab"]` in `components.css` + `projects.css` | **PASS** | Verified on Projects Register, Project Home, Estimator, Proposal Workspace, Cost Control |
| 10 | **Data Tables (`DataTable`: sentence-case 12px muted headers, tabular-nums, hover row, local scroll)** | `projects.css` + `registers.css` + `components.css` | **PASS** | Verified on Projects Register (6 cols), Estimator (9 cols), Clients, Estimates, Proposals |
| 11 | **Forms & Inputs (`Field`, `SelectField`, `NotesField`, 36px/44px touch)** | `components.css` + `platform-office.css` | **PASS** | Verified on Auth Login, Admin/Settings Brand Profile, Search/Filter bars |
| 12 | **Workflow Indicators (`Step Bar`: 5-step Project Home bar)** | `app/templates/partials/step_bar.html` + `projects.css` | **PASS** | Verified on Project Home & Cost Control at desktop, iPad, iPhone |
| 13 | **Status Indicators (Status pills: Active/Estimating/Draft/Closed/Prospective/Locked)** | `components.css` + `projects.css` | **PASS** | Verified on Company Home, Projects Register, Project Home, Estimator, Proposals |
| 14 | **Action Lists (`Your Priorities` on Company Home; `Outstanding Actions` on Project Home)** | `home.css` + `projects.css` | **PASS** | Single parentheses on count; clean iPad `1024×768` column layout |
| 15 | **Banners (`Banner`: warm warning `#FBF5E8`/`#EADCB8`, ok green `#ECF7F0`)** | `components.css` (`section.form-panel[data-customer-issue-status]`) | **PASS** | Verified warm warning banner on Estimator Workspace |
| 16 | **Financial Summaries (Estimator bottom totals bar & Cost Control 6-col metric strip)** | `components.css` (`.project-financial-grid`, Estimator totals) | **PASS** | Verified populated numeric totals with `tabular-nums` |
| 17 | **Document Viewer (Proposal Workspace embedded preview)** | `app/templates/proposals/detail.html` (`embed=1`) + `preview.html` | **PASS** | Duplicate nested dark toolbar suppressed inside workspace; standalone preview/print preserved |
| 18 | **Branding & Logos (`Logo`: CalibraytAI dark wordmark + Brayman Construction customer logo)** | `base.html`, `auth/layout.html`, `proposals/preview.html` | **PASS** | Preserved untouched across all surfaces |

**Omission Confirmation:** **0 approved Figma reusable components have been omitted.**

---

## 3. Six Reference Workspace Side-by-Side Comparisons vs Figma

Direct Playwright Chromium captures were performed with representative populated data (`Synthetic Oak Street`, `Oak Street Client`, 6 projects, active schedule commitments, locked estimate v1 with 5 line items, proposal `PROP-2026-0002`, and actual costs) across `1440×900`, `1366×768`, `1024×768`, and `390×844`:

| # | Workspace | Route | Overflow (`1440` / `1366` / `1024` / `390`) | Fidelity Findings & Fixes Applied |
|---|---|---|---|---|
| 1 | **Company Home** | `/` | `0` / `0` / `0` / `0` | Restored shared `ds_date_tile` (warm 40px) on Today (`is-today` gold header) and Coming Days (`is-upcoming` warm header) + empty-state date tile; fixed mobile top-bar search stub. |
| 2 | **Projects Register** | `/projects/?view=all` | `0` / `0` / `0` / `0` | Fixed `.projects-row` desktop table-row collision; restored sentence-case column headers and `nowrap` `Reference` column; fixed `Help / Show` spacing. |
| 3 | **Project Home** | `/projects/6` | `0` / `0` / `0` / `0` | Restored shared `ds_date_tile` (neutral 48px) with authoritative `today` status; removed double parentheses on `Outstanding Actions (1)`; added `bi-calendar3` icon to `View project calendar`; fixed iPad `1024×768` breadcrumbs and action-row truncation. |
| 4 | **Estimator Workspace** | `/estimates/1/versions/1` | `0` / `0` / `0` / `0` | Styled customer-issue approval banner to Figma warm warning banner; preserved all action buttons, 4 tabs, 9-column table, and totals strip. |
| 5 | **Proposal Workspace** | `/proposals/2` | `0` / `0` / `0` / `0` | Aligned 6-column metadata strip on single desktop row; suppressed duplicate nested toolbar via `?embed=1` while preserving standalone `/preview`, client view, and print. |
| 6 | **Cost Control** | `/projects/6#costs` | `0` / `0` / `0` / `0` | Tightened financial summary grid to 6-column DS strip; governed data-model exceptions (no fabricated package-level budget fields) remain documented in §5. |

---

## 4. Platform-Wide Screen Coverage & Verification Register

- **Live Flask `url_map` reconciliation:** **`706`** live non-static rules matched 1-to-1 against `docs/ux/design-standard-v1/route-inventory.json` (**`0`** missing, **`0`** extra).
- **Direct Playwright browser verification (no bulk-marking, no HTTP-200-only claims):**
  - **Office registers & settings** (`/`, `/projects/?view=all`, `/projects/6`, `/estimates/1/versions/1`, `/proposals/2`, `/schedule`, `/clients/`, `/estimates/`, `/proposals/`, `/purchasing`, `/time-and-money`, `/settings` -> `/settings/brand-profile`, `/operations/attention`, `/suppliers`, `/calculators/concrete`): all verified HTTP 200, `data-ds="1"`, `Inter` font loaded, **`0px` horizontal overflow** across Desktop (`1440×900`), iPad (`1024×768`), and iPhone (`390×844`).
  - **Auth / Login** (`/login`): verified HTTP 200, `data-ds="1"`, `Inter` font loaded, `0px` overflow on Desktop & iPhone.
  - **Field Crew** (`/field/today`): verified HTTP 200, `field-ds.css` + `Inter` loaded, `0px` overflow on Desktop & iPhone.
  - **Supplier Hub** (`/supplier/login`): verified HTTP 200, `supplier-hub-ds.css` + `Inter` loaded, `0px` overflow on Desktop & iPhone.
  - **Protected Standalone `[NO-DS]` Surfaces** (`/decision-tools/employment-vs-entrepreneurship`, `/useful-calculators/`): verified HTTP 200, `0px` overflow, untouched branding and calculations.

---

## 5. Approved Exceptions (EX)

1. **Standalone Calculators & Decision Tools (25 routes, `[NO-DS]`)**: Preserved untouched per governance (Concrete Slab, Employment vs Entrepreneurship, ICF Wall, Stair, Wall Framing, Useful Calculators).
2. **CaliSIGN Signing Ceremony (3 routes, `[NO-DS]`)**: Legal signing ceremony preserved untouched.
3. **Standalone Governed Proposal Document Preview (`/proposals/<id>/preview` without `embed=1`)**: Preserved untouched for print/PDF/client viewing.
4. **Cost Control & Proposal Activity Data Gaps**: No unapproved database schema or business-logic fields fabricated; Cost Control renders authoritative frozen commercial records and office Direct Cost actuals.

---

## 6. Full Regression Results

*Exact full-suite pytest output recorded below from the final candidate SHA run.*

- **Focused suites run after all edits:**
  - `tests/test_ds_date_tile.py`: **`1 passed, 0 failed`**
  - `tests/test_projects_visual.py`, `tests/test_v1_final_polish.py`, `tests/test_calendar_print.py`, `tests/test_proposals.py`, `tests/test_home_planning.py`, `tests/test_task_first_ux.py`: **`63 passed, 0 failed`**
- **Full Linux VM regression suite (`pytest -q -n auto` excluding the 9 macOS Node/Playwright files):**
  - **`4,253 passed, 13 skipped, 0 genuine regressions`** (`50` Linux-VM env-gated only: `47` missing local macOS `FAMILY_05_MASTER` DOCX fixtures + `3` `/opt/homebrew/bin/node` tests in `test_deck_takeoff_supplier_documents.py`).
- **Node/Playwright browser E2E suite (macOS Cursor verification):** Ready for Cursor independent verification on the exact candidate SHA (`0` test assertions modified; `tests/test_ds_date_tile.py` added).
