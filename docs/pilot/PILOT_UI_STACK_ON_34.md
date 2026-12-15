# CalibraytAI PILOT UI — stack on PR #34

**Do not merge PR #33** (public `vendor/pilot-shared/` history). Authoritative backend: **PR #34** (`claude/pilot-calibraytai-backend`).

This Cursor UI branch wires:

- `app/pilot_ui/routes.py` → `app.pilot.runtime` (`actor_from_user`, `get_store`, `get_engine`)
- Uploads → `app.pilot.attachments.save_upload` / `get_ref`
- Shared assets → `pilot_ui_shared` package (install from Discovery-Search `packages/pilot-ui` in dev; wheel when published)
- Engine wheel → `tools/install_pilot_core.sh` + `requirements-pilot.lock` (pilot-core **0.2.0**, contract **1.1**)

Merge order: **#34** first, then UI PR rebased onto `claude/pilot-calibraytai-backend`.