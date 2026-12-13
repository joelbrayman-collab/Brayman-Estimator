# CalibraytAI Design Standard V1 — platform coverage register

| Attribute | Value |
|-----------|--------|
| Status | Living register (Directive 002 corrective implementation) |
| Updated | 2026-12-13 |
| Branch | `corrective/design-standard-v1-shell-20261213` (WIP; merges toward PR #21 foundation line) |
| Authority | `docs/design-reference/calibraytai-figma-handoff-v1/CALIBRAYTAI_DESIGN_STANDARD_V1.md` |
| Route inventory | `docs/ux/design-standard-v1/route-inventory.json` (regenerate: `python3 tools/design_system/build_route_inventory.py`) |

## Purpose

Every contractor-facing **route** must be accounted for and mapped to a **screen**, **workflow step**, or **approved exception**. The six Figma reference pages define visual language, hierarchy, and interaction standards for the **entire** platform—not only those six URLs.

**Independent verification (Devin / visual capture) is not the same as Cursor implementation.** Do not mark anything **IV** until both dimensions below are complete.

## Status dimensions (orthogonal)

| Dimension | Code | Meaning |
|-----------|------|---------|
| **Implementation** | **OS** | No DS composition work merged for this surface (legacy or shell-only overlay). |
| **Implementation** | **IMP** | DS composition implemented on branch; functional regression tests updated; awaiting independent verification. |
| **Implementation** | **EX** | Approved exception (documented below); DS rules apply only where explicitly noted. |
| **Verification** | **OS** | Not independently verified (visual + functional). |
| **Verification** | **IV** | Independently verified: **visual compliance** and **functional compliance** both confirmed against Design Standard V1 / Figma handoff. |

**Register shorthand “coverage”** (in `route-inventory.json`): use **IV** only when `implementation` is **IMP** or **EX** (where applicable) **and** `verification` is **IV**; otherwise **OS**.

## Route accounting (full platform)

| Metric | Value | Notes |
|--------|-------|--------|
| Prior audit cited | **621** | Count of `@*.route` handlers under `app/routes/` (approx.; tooling may differ by dedupe). |
| `app/routes/` decorators only | **608** | `@*_bp.route` in `app/routes/**/*.py` (last manual rg). |
| **Authoritative inventory** | **658 unique / 661 decorators** | Includes `app/routes`, `app/project_controls/routes.py`, `app/plan_intelligence/routes.py`, `app/__init__.py` (`@app.route`). |

Each row in `route-inventory.json` includes: `blueprint`, `path`, `file`, `module`, `kind` (`page` \| `action` \| `api` \| `fragment`), `implementation`, `verification`, `screen` (when classified), `notes`.

**Default for all routes until classified:** `implementation: OS`, `verification: OS`. Update rows as each module slice lands; do not silently omit paths.

### Screen / workflow mapping (by route module)

| Module group | Representative screens / workflows | Implementation | Verification |
|--------------|--------------------------------------|----------------|--------------|
| Shell + nav | All authenticated office pages | **IMP** | **OS** |
| `main` | Company Home `/` | **IMP** | **OS** |
| `projects` | Projects register, Project Home | Register **IMP**; detail **IMP** (Figma page intro, 5-step workflow bar, metadata strip, 60/40 Outstanding Actions / Upcoming Commitments, function tabs) | **OS** (Chromium capture resumed) |
| `estimates`, `guided_estimating` | Estimator list + version workspace | List **IMP**; version workspace **IMP** | **OS** |
| `proposals`, `proposal_*` | Proposal workspace | List **IMP**; detail **IMP** | **OS** |
| `costs_and_pricing`, `project_controls`, `approved_costs` | Cost Control | **IMP** (Costs tab) | **OS** |
| `schedule`, `calendar_feed` | Schedule | Shell **IMP**; calendar chrome **IMP** (`registers.css`) | **OS** |
| `clients` | Clients register | **IMP** | **OS** |
| `documents`, `construction_drawings`, `site_plans`, `deck_takeoff` | Documents / drawings | **OS** | **OS** |
| `field`, `field_operations`, `time_entry`, `punch_list` | Field Crew (Stage 2 / mobile shells) | **OS** | **OS** |
| `supplier_*` | Supplier Hub | **OS** | **OS** |
| `training` | Training Centre | **OS** | **OS** |
| `auth` | Login / session | **OS** | **OS** |
| `api_v1`, `identity_api`, webhooks | API / fragments (no DS page) | **EX** (non-UI) | **EX** |
| `calculators`, `useful_calculators`, `calculation_mapping*` | Pinned calculators | **EX** | **OS** |
| `plan_intelligence` | Plan intelligence tooling | **OS** | **OS** |

## Global shell (all authenticated office surfaces when `DESIGN_SYSTEM_V1` on)

| Surface | Implementation | Verification | Notes |
|---------|------------------|--------------|--------|
| Sidebar (8 primaries + More) | **IMP** | **OS** | Estimator + Proposals restored per DS; Home label |
| DS header | **IMP** | **OS** | `header_ds.html`; Cal in search region |
| Breadcrumb row + universal Back | **IMP** | **OS** | `ds-crumbrow` + `back_button.js` |
| Tokens, components, icons | **IMP** | **OS** | `app/static/css/design-system/*` |
| Login / sign-out | **IMP** (`auth-ds.css`) | **OS** | Office login card; `?ds=0` rollback |
| Field Crew shell | **IMP** (token skin `field-ds.css`) | **OS** | Stage 2 workflows unchanged |
| Supplier Hub shell | **IMP** (token skin `supplier-hub-ds.css`) | **OS** | |
| Training Centre | **IMP** (token skin `training-ds.css`) | **OS** | |

## Six Figma reference workspaces

| Workspace | Route | Implementation | Verification | Notes |
|-----------|-------|------------------|--------------|--------|
| Company Home | `/` | **IMP** | **OS** | `dashboard.html` + `home.css` |
| Projects register | `/projects/` | **IMP** | **OS** | Four tabs, table register |
| Project Home | `/projects/<id>` | **IMP** | **OS** | `project_home_tabs.js`; 60/40 overview via `components.css`; no `hub-back` when DS on |
| Estimator workspace | `/estimates/.../versions/<id>` | **IMP** | **OS** | Tabs + dominant line-item table (`est-tabs-on`) |
| Proposal workspace | `/proposals/<id>` | **IMP** | **OS** | Tabs + consolidated viewer chrome |
| Cost Control | project Costs | **IMP** | **OS** | Costs tab + cc-tabs; seeded actuals in capture |
| Estimates register | `/estimates/` | **IMP** | **OS** | `registers.css` sticky grid |
| Proposals register | `/proposals/` | **IMP** | **OS** | `ds-register-scroll` table |
| Clients register | `/clients/` | **IMP** | **OS** | `ds-page-header` + scroll card |

## Stage 1 office sweep (`capture_modules.py --sweep`)

Shell inherits DS when authenticated. Composition is separate from shell.

| Path | Shell (impl) | Composition (impl) | Verification |
|------|-------------|---------------------|--------------|
| `/` | IMP | IMP | OS |
| `/projects/` | IMP | IMP | OS |
| `/schedule` | IMP | IMP (chrome) | OS |
| `/clients/` | IMP | IMP | OS |
| `/estimates/` | IMP | IMP | OS |
| `/proposals` | IMP | IMP | OS |
| `/purchasing` | IMP | OS | OS |
| `/time-and-money` | IMP | OS | OS |
| `/more`, `/admin` | IMP | IMP (link-hub grid) | OS |
| `/operations/attention` | IMP | OS | OS |
| `/cost-library/`, `/assemblies/`, `/pricing-engine/` | IMP | OS | OS |
| `/calculators/*` | IMP | **EX** | OS |
| `/decision-tools/` | IMP | **EX** | OS |
| `/documents`, project documents | IMP | OS | OS |
| `/settings/*`, brand, people, crews | IMP | OS | OS |
| `/getting-started`, `/help` | IMP | OS | OS |
| `/login` | — | IMP | OS |

## Approved exceptions (EX)

- **Proposal Activity tab** — no activity feed; three tabs only.
- **Cost Control** — Package Controls, Commitments, forecast/ETC/variance where no authorized data/logic exists.
- **Projects register** — no project-manager or target-complete columns in data model.
- **Pinned platform calculators** and **Decision Tools** — owner-approved departures; DS spacing/tokens where safe.
- **Financial fields** — permission-gated; hidden where existing ACL requires.
- **API / webhook / fragment routes** — not contractor DS pages; tracked in inventory as **EX** (non-UI).

## Verification protocol

- **Functional (Cursor):** `.venv-verify/bin/python -m pytest` focused suites after each slice; full suite before milestone close.
- **Visual regression (Cursor development):** `python3 tools/design_system/capture_reference_six.py .cursor-verify-ds-captures` — six reference workspaces + shell metrics; compare RMS vs Figma PNGs (`docs/ux/design-standard-v1/acceptance/visual-regression-cursor.md`). **Does not set IV.**
- **Stage 1 sweep gallery:** `python3 tools/design_system/capture_modules.py /tmp/stage1 --sweep` then `python3 tools/design_system/build_stage1_sweep_report.py --capture-dir /tmp/stage1 --out docs/ux/design-standard-v1/acceptance/stage1-sweep-report-20261213.html`. Add `--device ipad` / `iphone` reports for mobile shells.
- **Independent (Devin):** Practice SHA + platform-wide visual and functional compliance. Only then set `verification: IV`.

## Next implementation sequence (Directive 002)

1. Shell — **IMP** (tests green for nav).
2. Company Home — **IMP**; verification **OS**.
3. Projects List — **IMP**; verification **OS**.
4. Project Home — **IMP** (composition slice); verification **OS**; Estimator → Proposal → Cost Control next.
5. Stage 1 sweep paths (admin, settings, purchasing, …) — shell **IMP**; composition **OS** → progressive `build_stage1_sweep_report.py` captures.
6. Field Crew / Supplier Hub / Training token skins landed; deepen page composition per module.
7. Mobile viewports (`capture_modules.py` ipad/iphone) + dedicated field layouts.