# CalibraytAI Design Standard V1 — platform coverage register

| Attribute | Value |
|-----------|--------|
| Status | **Directive 002 close (Cursor IMP)** — IV pending Devin |
| Updated | 2026-12-13 |
| Branch | `corrective/design-standard-v1-shell-20261213` |
| Completion report | `docs/ux/design-standard-v1/DIRECTIVE-002-COMPLETION-REPORT-20261213.md` |
| Route inventory | `docs/ux/design-standard-v1/route-inventory.json` (`ds_implementation_closed`: 2026-12-13) |

## Implementation vs verification

| Dimension | Platform status |
|-----------|-----------------|
| **Implementation (IMP)** | **Closed (Cursor)** — shell, six Figma workspaces, platform-office layer, Stage 2 skins, registers |
| **Verification (IV)** | **OS** — Devin only; production unauthorized |

## Route accounting

| Metric | Value |
|--------|-------|
| Unique routes | **658** |
| Page routes marked IMP in inventory | **432** (UI modules; excludes EX/api/action) |
| Verification IV | **0** (by policy) |

## Global surfaces

| Surface | Implementation | Verification |
|---------|----------------|--------------|
| Office shell + nav | IMP | OS |
| `platform-office.css` (all `base.html` office pages) | IMP | OS |
| Login (`auth-ds.css`) | IMP | OS |
| Field Crew (`field-ds.css`) | IMP | OS |
| Supplier Hub (`supplier-hub-ds.css`) | IMP | OS |
| Training Centre (`training-ds.css`) | IMP | OS |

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