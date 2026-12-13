# Release gate run ds1-20261213-111118 (candidate 49d1b3f, Mac) and the work done after it

Status: development stopped by the owner at 12:59 (13 Dec 2026) pending Cursor's independent audit. Nothing here is deployed.
The deployed Practice build is 49d1b3f4aaec860d05a1a87aee7884cdf5e066e1 (PR #21 head). This branch holds the uncommitted
work done after the gate stopped, so it is preserved and not mixed into the audited SHA.

Gate result at 49d1b3f: Python 4363 passed, no skips, contractor walk and Cal tests passed; browser checks 265 of 337 passed, 24 failed
(STOPPED at the browser step). Files: gate.log, ds1-browser.txt (the Mac's output).

Causes found and changes made on this branch (in the order of the failures):
- app/static/js/back_button.js: form.method is an element when a field is named "method" -> TypeError on pricing-engine/policies/new (fixed); only trusted events mark a form dirty.
- app/static/js/calendar-months.js: the month box re-opens on its month after the late refit (3 calendar checks).
- app/static/css/design-system/shell.css: the Back control's hit area no longer covers the line above ("Return to the wizard" could not be clicked); the Calendar page gets back 10px under the breadcrumb row.
- tools/release/evidence_*.mjs: release checks updated for Project Home tabs (open the tab), and for the Figma Company Home (title "Get to Work", "Your Priorities", Get to Work band first, cards "Set Up a Project / Price a Job / Review an Estimate").
- tests/test_global_back_button.py: three regression tests for the above.

Still failing in this sandbox's re-run (latest-rerun_*.txt), not fixed because work was stopped:
- evidence_first_day step 11 (expects "TAX (13.00%)" text), evidence_selected_work step 8 (expects "Flooring"), evidence_roles step 13 ("Accepted by Pat Synthetic Owner"),
  evidence_internal_approval steps 8-12 (proposal send / freeze flow, probably hidden by the Proposal tabs). Causes not yet confirmed.
- first-rerun_* files are the first re-run (before the later fixes); latest-rerun_* are the most recent for the scripts re-run last.
