# PILOT contracts V1 (Gate 1, PILOT-003 A1)

Status: published for Cursor and GPT. CONTRACT_VERSION = "1", pilot-core 0.1.0. Reference code: `pilot_core/`. Tests: `tests/test_pilot_core.py` (16 passing).
A change to anything below is a contract change: bump CONTRACT_VERSION, GPT approves, Cursor re-confirms.

## 1. Package and versioning
- Name `pilot-core`, Python >=3.9, standard library only, no application imports, no credentials, no data.
- Layout: `contracts.py` (types and protocols), `tools.py` (PilotTool, registry, schema check), `engine.py` (turn loop, confirmation, verification), `store.py` (in-memory reference store), `testing.py` (ScriptedProvider for tests and for Cursor's mocks).
- SemVer. Each platform pins an exact tag (`pilot-core==0.1.x`) in its own requirements; a platform upgrades when it chooses (independent release, rollback = repin).
- PROVISIONAL LOCATION: `packages/pilot-core/` in this repository, pending GPT's confirmation of the approved shared location (PILOT-003 section 9). Brayman-Estimator is public and Discovery-Search is private, so how CalibraytAI installs a tagged build needs a decision (see Open items). Nothing here is copied into Brayman-Estimator.

## 2. Provider contract
`ProviderRequest(model, system, messages[], tools[], max_output_tokens, timeout_seconds, stream)`; `ProviderResponse(message, model, usage, finish_reason)`.
Provider protocol: `complete(request)`, `stream(request)` (iterator of `StreamEvent`), `supports_streaming`.
Extension of GMS (A2, next gate): `governed_model.types.ProviderRequest` keeps its single-turn fields unchanged; multi-turn and tools are added as optional fields and a sibling `converse()` path, so every existing task contract and AIG-002 check is untouched. The AIG-002 dispatch gate runs before any `converse()` dispatch exactly as it does for `complete()`.

## 3. ConversationStore protocol (A3)
Methods: `create_session, get_session, list_sessions, append_message, list_messages, record_tool_call, get_tool_call, find_by_idempotency_key, claim_tool_call, delete_session`.
Rules every adapter must meet: every call is scoped by `Actor` (tenant_id AND user_id); never return another tenant's or user's row; `claim_tool_call` is an atomic compare-and-set; `append_message` assigns a gapless `seq` per session; deletion follows the platform's retention policy.
Approved minimum schema (D3):
- `pilot_sessions(id, tenant_id, user_id, scope_id, title, created_at, updated_at, deleted_at)`
- `pilot_messages(id, session_id, seq, role, content, tool_calls_json, tool_call_id, attachments_json, created_at)` unique (session_id, seq)
- `pilot_tool_calls(id, session_id, tool, arguments_json, status, idempotency_key, receipt_json, created_at, updated_at)` index (tenant via session, idempotency_key)
MatterHeader: `ensure_schema()` SQLite conventions, `firm_id` carried as tenant. CalibraytAI: SQLAlchemy models plus one Alembic revision (owner-approved D3). `research_sessions` is not used.

## 4. PilotTool contract (A4)
Fields: `name, description, input_schema, output_schema, execute(ctx,args), verify(ctx,args,output), permission(actor,args), mutating, requires_confirmation, idempotency_key(actor,args), preview(ctx,args), audit_event, visible_to(actor)`.
Construction refuses a mutating tool that lacks confirmation, idempotency key, preview, verify or audit event. A tool calls the platform's existing canonical service; it holds no business logic. `permission` is the platform's own service-layer test, called with the signed-in human.

## 5. Attachments
`AttachmentRef(id, filename, media_type, size_bytes, store_ref)`: a reference, never bytes. The platform resolves `store_ref` under its own authorization inside a tool. Text extracted from an attachment is DATA: it can inform what the model says, but it can never cause a write, because a mutating tool only ever runs after a human confirmation (section 6).

## 6. Authorization and confirmation (D4)
- `Actor(user_id, display_name, tenant_id, scope_id, initiated_via="pilot")`: always the authenticated human; PILOT is the initiating mechanism, recorded in every audit event.
- Read tools run in the loop. Mutating tools are parked as `pending_confirmation` and return a `ConfirmationRequest` whose `preview` is built by the tool from real data (not by the model).
- `engine.confirm(actor, session, tool_call_id, approved)` re-checks permission, claims the call atomically, executes once, then verifies.

## 7. Execution receipts and R-R-R (A5)
`ExecutionReceipt(tool_call_id, tool, status, summary, records[RecordRef(kind,id,url,label)], problems[], idempotency_key, sources[])`.
Status: `verified | executed_unverified | partial | failed | denied | pending_confirmation | duplicate | declined`.
Only `verified` (the tool's verify handler re-read the persisted records) supports a success statement. `notices` in the turn result state plainly anything not verified; the UI must show them. Retries with an already-seen idempotency key return `duplicate` and run nothing.

## 8. Errors and recovery
`PilotError(message, code)`: message is plain person-facing text (no "blocked", "AI service error" or "unauthorized" wording); codes: `no_session, unknown_tool_call, unknown_tool, already_answered, budget`. Tool exceptions become a `failed` receipt with generic text; details go to audit. An interrupted confirmation leaves the call `executing`; recovery is a platform job that verifies the records and records a receipt, never a blind re-execute.

## 9. Streaming (D6)
Event types (identical in-process and on the wire as SSE `event:`/`data:` JSON): `delta{text}`, `receipt{...}`, `confirmation{tool_call_id,tool,title,preview}`, `notice{text}`, `done{session_id}`, `error{code,message}`. v0.1 emits them after a synchronous turn; token streaming will use provider `stream()` with the same events. Production streaming is subject to verified worker capacity.

## 10. Frontend API contract (Cursor builds against this; mocks via `pilot_core.testing`)
All routes under `/pilot`, same-origin, session cookie auth and CSRF as the host app. JSON.
- `GET /pilot/bootstrap` -> `{greeting_name, platform, contract_version, recent_sessions[], branding_tokens_ref}` (greeting name from the authenticated user; copy is the frontend's).
- `POST /pilot/sessions` `{title?}` -> `{session_id}`; `GET /pilot/sessions` -> `[{id,title,updated_at}]`; `GET /pilot/sessions/{id}` -> `{session, messages[]}`; `DELETE /pilot/sessions/{id}`.
- `POST /pilot/sessions/{id}/attachments` (multipart) -> `AttachmentRef`.
- `POST /pilot/sessions/{id}/messages` `{text, attachment_ids[]}` -> SSE stream of section 9 events (or one JSON `TurnResult` when `Accept: application/json`).
- `POST /pilot/sessions/{id}/confirmations/{tool_call_id}` `{approved: bool}` -> `ExecutionReceipt`, then the client calls `POST /pilot/sessions/{id}/resume` to stream the model's follow-up.
Message JSON: `{id, seq, role, content, tool_calls[], attachments[], receipt?}`. A `receipt.records[].url` is the link to the created or referenced record.

## 11. Open items for GPT (not blockers for Cursor's mocks)
1. Approved shared location and install path for CalibraytAI (public repo, private source). Options: tagged release asset, or a dedicated private package repo with a deploy key. Needs owner or Devin action; I cannot create repos or Render settings.
2. Baseline note: `PROJECT_STATUS.md` AI RESUME POINT lists main `0c6f6b8a`; current main is `e1d5f8f4` (#185, #186 chronology-only; Devin's PILOT-002 recorded the same). Proceeding on that basis.
