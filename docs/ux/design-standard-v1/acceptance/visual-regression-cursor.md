# Design Standard V1 — Cursor visual regression (Chromium)

| Attribute | Value |
|-----------|--------|
| Updated | 2026-12-13 |
| Tool | `python3 tools/design_system/capture_reference_six.py <out_dir>` |
| Reference PNGs | `docs/design-reference/calibraytai-figma-handoff-v1/reference-screenshots/` |

## Policy

- Captures use **synthetic data only** and **Playwright bundled Chromium** (`tools/design_system/_browser.py`).
- **Cursor RMS compare is a development aid** — it does **not** set register **IV**. Independent verification remains **Devin** (visual + functional).

## Latest run (branch `corrective/design-standard-v1-shell-20261213`)

**Side-by-side report (images):** open in a browser:

`docs/ux/design-standard-v1/acceptance/visual-comparison-report-20261213.html`

PNG captures: `docs/ux/design-standard-v1/acceptance/captures-cursor-20261213/` (+ `reference_six.json` RMS telemetry).

Approximate RGB RMS vs Figma handoff screenshots (lower is closer; prototype ≠ production data):

| Workspace | 1366×768 RMS | 1440×900 RMS |
|-----------|--------------|--------------|
| Company Home | see `reference_six.json` | ~40 |
| Projects register | see JSON | ~27 |
| Project Home | see JSON | ~42 |
| Estimator | see JSON | ~38 |
| Proposal workspace | see JSON | ~61 (largest gap — composition in progress) |
| Cost Control (Costs tab) | see JSON | ~43 |

## Shell checks (all six captures)

From `reference_six.json`: `data-ds=1`, `shell-header-ds` present, `overflowX=0` at desktop viewports.

## Corrective queue (from compare)

1. **Proposal workspace** — align page intro + metadata strip + viewer chrome with Figma; hide duplicate legacy blocks when tabs on.
2. **Header utility controls** — raise sub-44px header icons to DS control height where desktop allows.
3. **Cost Control** — cc-subtabs metric strip vs Figma CostControl reference.
4. Continue Stage 1 sweep + mobile viewports via `capture_modules.py` / extended reference script.