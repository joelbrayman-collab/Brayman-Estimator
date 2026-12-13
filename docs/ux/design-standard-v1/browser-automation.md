# Design Standard V1 — browser automation (Chromium-only)

| Attribute | Value |
|-----------|--------|
| Updated | 2026-12-13 |
| Branch | `corrective/design-standard-v1-shell-20261213` |

## Policy

- **Never** launch the user's default **Google Chrome** profile during capture or CI (`/Applications/Google Chrome.app` headless loops caused macOS SIGABRT on Joel's Mac, Dec 2026).
- Default: **Playwright bundled Chromium**, headless, ephemeral profile — `tools/design_system/_browser.py`.
- System browser only when `CHROME_PATH` or `CALIBRAYT_USE_SYSTEM_CHROME=1` (isolated temp profile).

## Suspend switch

Repo file **`.calibrayt-suspend-browser-automation`** or env `CALIBRAYT_SUSPEND_BROWSER_AUTOMATION=1` blocks all launches via `_browser.launch()`.

## Resumption checklist

1. Confirm no foreign pytest is spawning system Chrome (e.g. PMC `support_chrome_eval.py`).
2. Run smoke: `CALIBRAYT_CHROMIUM_SMOKE_FORCE=1 .venv-verify/bin/python tools/design_system/smoke_chromium.py` → `OK: bundled Chromium smoke`.
3. Remove `.calibrayt-suspend-browser-automation` from repo root.
4. Run progressive captures: `python3 tools/design_system/capture_modules.py <outdir>` (synthetic DB only).
5. Classify visual verification in `platform-coverage-register.md` (**IV** only after independent visual + functional pass).

## Progressive verification

Capture and compare reference workspaces as each composition slice lands (Project Home → Estimator → Proposal → Cost Control → Stage 1 sweep → mobile).