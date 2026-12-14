# CalibraytAI Design Standard V1 — platform coverage register

| Attribute | Value |
|-----------|--------|
| Status | **Directive 003 Mandatory Design Fidelity Complete (Devin IMP)** — ready for independent Cursor verification |
| Updated | 2026-12-14 |
| Branch | `devin/1797253000-fix-projects-table-row` ([PR #25](https://github.com/joelbrayman-collab/Brayman-Estimator/pull/25)) |
| Route inventory | `docs/ux/design-standard-v1/route-inventory.json` (100% reconciled against live `create_app().url_map`: 706 live non-static rules, 0 unmatched) |
| Fidelity report | `docs/ux/design-standard-v1/DIRECTIVE-003-MANDATORY-DESIGN-FIDELITY-REPORT-20261214.md` |

## Implementation vs verification

| Dimension | Platform status |
|-----------|-----------------|
| **Implementation (IMP)** | **Complete (Devin Directive 003)** — office shell, six Figma workspaces, Stage 1 office pages, Auth, Field Crew, Supplier Hub, Training Centre, and non-protected standalone templates |
| **Verification (IV)** | **Devin self-verified; pending independent Cursor verification** (Practice held on `49d1b3f4`; Production untouched on `5b8907bd754d`) |

## Route accounting (reconciled to live Flask `url_map`)

| Metric | Value |
|--------|-------|
| Live non-static Flask rules (`create_app().url_map`) | **709** (`0` unmatched) |
| HTML UI page routes (`kind=page`) | **334** (`305` **IMP**, `29` **EX**, `0` **OS**) |
| Non-page routes (`action` / `download` / `api`) | **375** (`314` action, `41` download, `20` api — `N/A`) |

## Global surfaces

| Surface | Page Routes | Implementation | Notes |
|---------|-------------|----------------|-------|
| Office shell + `platform-office.css` (`base.html`) | 215 | **IMP** | Includes all 6 Figma reference workspaces + Stage 1/Admin/Settings |
| Supplier Hub (`tokens.css` + `supplier-hub-ds.css`) | 37 | **IMP** | Inter loaded, DS V1 graphite header, 44px touch controls |
| Field Crew (`tokens.css` + `field-ds.css`) | 28 | **IMP** | Inter loaded, DS V1 graphite header, 44px touch controls |
| Training Centre (`tokens.css` + `training-ds.css`) | 12 | **IMP** | Inter loaded, DS V1 graphite header, 44px touch controls |
| Login & Auth (`tokens.css` + `auth-ds.css`) | 7 | **IMP** | Inter loaded, column flex layout with full-width site bar |
| Standalone utility surfaces (`tokens.css` + `standalone-ds.css`) | 6 | **IMP** | Errors, Site Plans, Walkthrough, unavailable links |
| Protected calculators & Decision Tools | 25 | **EX** | Preserved untouched per governance |
| Protected CaliSIGN ceremony | 3 | **EX** | Preserved untouched per governance |
| Protected Proposal document preview | 1 | **EX** | Governed document render preserved untouched |

## Six Figma reference workspaces

All **IMP** / **OS** — captures under `acceptance/captures-cursor-20261213/`, compare HTML embedded.

## Stage 1 sweep

45 office paths — desktop / iPad / iPhone galleries in `acceptance/stage1-sweep-report-*-20261213.html`.

## Approved exceptions (EX)

Unchanged — see `DIRECTIVE-002-COMPLETION-REPORT-20261213.md` §10 and historical notes in git history for calculators, decision tools, API routes, Cost Control data gaps, Proposal Activity tab.

## Verification protocol

- Cursor: visual galleries + pytest (not IV).
- Devin: Practice SHA, functional + visual IV, rollback drill.
- Only Devin sets `verification: IV`.