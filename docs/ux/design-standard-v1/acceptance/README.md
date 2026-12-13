# Design Standard V1 — Practice acceptance package (working draft)

Branch `feature/design-standard-v1-foundation`, draft PR #21. Reference: `docs/design-reference/calibraytai-figma-handoff-v1/`.

## Screenshots
- `figma-reference/` — the six approved reference pages rendered from the prototype source (1366x768).
- `desktop/`, `ipad/` (820x1180), `iphone/` (390x844) — the implemented pages on a synthetic database (never real data):
  Company Home, Projects register, Project Home (and its Overview tab), Estimate version, Proposal, Estimates list, Proposals list.
- Estimator: all four tabs (`estimate_version_tab_estimate`, `_pricing___markup`, `_summary`, `_version_history`).
- Proposal: all three tabs (`proposal_detail_tab_proposal`, `_approvals`, `_revision_history`); no Activity tab (no activity feed exists).
- Cost Control: `cost_control_authorized*` (Practice test user with the Project Performance grant: Cost Overview and Actual Costs sub-tabs)
  and `cost_control_unauthorized` (no Costs tab). Measurements in `cost_control.json`; page measurements in `modules.json`.
  Not built, because the app has no data or logic for them and adding it would be new business logic: Package Controls,
  Commitments, forecast / ETC / variance, exceptions table.

## Verification tools (Mac and Linux; set CHROME_PATH to override the browser)
- `tools/design_system/capture.py <dir> <w> <h>` — Home, Projects, Project Home (before/after).
- `tools/design_system/verify_project_tabs.py <dir> <w> <h>` — Project Home tabs on desktop, iPad and iPhone.
- `tools/design_system/verify_back_and_mobile.py <dir>` — Back behaviour; iPhone overflow and touch targets.
- `tools/design_system/capture_modules.py <dir> [--sweep]` — Estimator and Proposal (every tab) and 45 other Stage 1 pages on three devices.
- `tools/design_system/capture_cost_control.py <dir>` — Cost Control as an authorized and an unauthorized user on three devices.

## Results so far (Linux sandbox)
- No horizontal overflow on any captured page at iPhone or iPad widths.
- 44px touch targets met on Home, Projects, Project Home, Estimator and Proposal pages at iPhone and iPad widths.
  Known residuals: checkboxes and radios are 24px (their labels are the 44px target); a few module links
  (Cost Library tabs, Schedule date links) and the pinned Decision Tools buttons remain under 44px.
- Logos: transparent PNGs placed directly on the surface; no plate behind any logo.

## Still required before Production authorization
- Full release regression gate including the Mac-dependent tests (Family 05 master): must run on the Mac.
- Practice rollback rehearsal (redeploy of the previous verified release): Devin only; see ROLLBACK.md.
- Cursor independent verification of the Estimator/Proposal/Cost pages and the remaining Stage 1 pages at the final release-candidate SHA.
- Field Crew, Supplier Hub, signing, sign-in and Training Centre (Stage 2) and Field Crew mobile workflows (camera, photo upload, time entry) are not started.

Refreshed at 794a725: project_home.png and project_home_overview_tab.png on all three devices now show the Overview pair with the closed "More about this job" section.
