# PILOT chat (CalibraytAI) — PILOT-003 Gate 2

Status: IMPLEMENTED ON BRANCH `claude/pilot-calibraytai-backend`; OFF unless `PILOT_ENABLED=1`; NOT in Practice; NOT in Production.
Authority: Joel's PILOT-003 decisions D2 (Augure, separate budget US$10/month), D3 (tables and an approved Alembic revision), D4 (every action runs as the signed-in person; changes need confirmation).

- Engine: the shared `pilot-core` package (never vendored here). Installed by `tools/install_pilot_core.sh` from the hash pinned in `requirements-pilot.lock`; the wheel is read from the private artifact-only repository with `PILOT_CORE_READ_TOKEN` (a host secret, never committed).
- Storage: `pilot_sessions`, `pilot_messages`, `pilot_tool_calls`, `pilot_usage` (Alembic `e4c7d0f3a6b8`, one head after `d3b6c9e2f5a7`). Tenant = organization, every read also scoped by user. A partial unique index lets the database refuse a second live run of one idempotency key.
- Provider: `app/pilot/augure.py`, OpenAI-style `/chat/completions` over urllib, same Augure account settings as the estimating assistant (`AI_BASE_URL`, `AI_API_KEY`, `AI_MODEL`, `AI_RATE_IN_PER_M`, `AI_RATE_OUT_PER_M`; optional `PILOT_MODEL`).
- Budget: `app/pilot/budget.py`, `PILOT_MONTHLY_CAP_CENTS` (default 1000), checked before every provider call, ledger in `pilot_usage`. The estimating assistant's budget and table are untouched.
- Tools (read-only): `find_records` (wraps Cal Find It, same permissions) and `project_overview` (organization-scoped).
- Uploads: PDF, PNG, JPEG, WebP by file signature, 25 MB, stored per organization with a sidecar naming the uploader; only that user can use it. PDF text is extracted once and sent as labelled data.
- No mutating tool exists yet. Duplicate-customer warning (D5) and confirmation-gated tools are next.
