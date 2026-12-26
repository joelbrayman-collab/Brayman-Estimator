# ADR-060: Governed AI reasoning boundary for conversational CalibraytAI

| Field | Value |
|-------|--------|
| Title | ADR-060: Governed AI reasoning boundary for conversational CalibraytAI |
| Status | **Proposed** (CAL-AI-GOV-01; not Accepted until Joel approves) |
| Date | 2026-12-26 |
| Package | CAL-AI-GOV-01 (docs/ADR only). Authority: Owner Go, MH-COORD-001, 25 Dec 2026; brief `BRIEF_CAL_AI_GOV_01_20261226` in Discovery-Search `docs/p_team/` at `5b9ec6f8` |
| Follow-on | CAL-CHAT-P1 is **not authorized** by this ADR. It stays on hold until this ADR is Accepted, its Feature Gate questions are answered and an Alembic Rule 7 migration is approved |

## Context

CalibraytAI holds commercially sensitive records: estimates, costs, margins, labour rates, employee compensation, supplier prices, customer details and uploaded plans. A conversational assistant must let a person ask any question, challenge an answer, change direction and ask for a report laid out the way they want. It must do that without ever widening what that person may see, without changing a record, and without letting a model read the database or invent a figure.

Two facts shape the decision.

1. The platform already separates what a person may see. Organization scope (`get_current_organization_id`, `organization_id` on records), access domains (`app/services/access_domains.py`: `COMPANY_MANAGEMENT`, `PROJECT_PERFORMANCE`, the `FIELD_ONLY` restriction) and financial access (`app/services/financial_access.py`: `can_view_project_economics`, `can_view_employee_cost`, `can_issue_customer_estimate`) are the authorities. A conversational layer must call them, never replace them.
2. The PILOT backend and UI PRs (#34, #33) are open and unmerged. They give a shared engine (`pilot-core`, pinned) and a first read-only slice, but their provider is a direct, ungoverned model path (see Compatibility). Their approvals do not satisfy this gate.

## Decision

**Records and calculations are deterministic. A model only interprets, compares, challenges and structures, and only over data the deterministic layer has already authorized and redacted.**

### 1. Boundary

| Deterministic (owned by existing services) | Governed AI (this boundary) |
|---|---|
| Reading records, quantities, prices, totals, margins, dates | Interpreting a question; choosing which allowlisted read tools to call |
| Financial calculations and rollups | Comparing already-computed results; explaining a difference |
| Authorization, redaction, export rendering | Challenges and pivots; proposing a report layout (sections, order, columns) |
| Persistence, audit | Plain-language phrasing of authorized results |

Rules:

- A figure shown to a person comes from a tool result or a deterministic calculation, never from model arithmetic or memory. A model statement that contains a number, amount or date that is not in a cited tool result is removed before display.
- **Independent factual-support check for every substantive claim.** A citation that merely exists is not support. Every substantive claim a model produces, in a chat reply or in a bespoke report, including every claim in a comparison table cell and every sentence of a section introduction, must pass a support check that is separate from the model and from the claim's own citation, run on the current authorized tool results it cites. The check applies to nonnumeric claims as well as numbers, amounts and dates: who did what, to whom, whether something happened or did not, status, ownership, approval, and any comparison or verdict between records. It must at least detect: wording the cited results do not contain; negation or polarity opposite to the cited result ("approved" against "not approved", "paid" against "unpaid"); opposite outcome words; named parties or roles in a different order from the cited result (A did X to B against B did X to A); and a bare verdict ("Yes", "No", "Met", "Gap", "Confirmed") that states no checkable content. A lexical or numeric check is a floor, not a proof of entailment, so it refuses when in doubt.
- **Fail closed.** A claim, cell or sentence that fails, or whose support cannot be decided (unknown permission, a result that can no longer be read, an undecidable check), is removed from a chat reply with the count disclosed, and makes a report export refuse (409 with check codes only, no content). Nothing unsupported is displayed, exported or carried into a later turn, and prior assistant prose is never evidence: the check re-reads the current authorized results each time.
- The model never receives a database handle, a SQL string, a session or a model class. It names an allowlisted tool and typed arguments; the platform runs it.
- Reuse existing read-only domain services, financial calculations and export builders. A new read path is added only by a follow-up that names it in the tool contract below.
- No commercial mutations. No estimate, proposal, price, order, approval, customer or schedule is created, changed, sent or deleted by this feature. Any later mutating capability needs its own ADR and the confirmation and idempotency rules of `pilot-core`.

### 2. Read-only tool contract

A tool is callable only if it is in the allowlist, which lives in code and is changed only by an approved PR. Every tool declares:

| Field | Requirement |
|---|---|
| `name`, `version` | Stable identifier and contract version |
| `input` | JSON-schema subset with `additionalProperties: false`, typed ids and bounded strings; no free-form query text reaches a database layer |
| `output` | Typed record list plus `sources` (record type, id, URL the person can open), `data_class`, `requires` (the permissions that produced it) and `redacted: bool`. Text is labelled as data, never instructions |
| `requires` | Organization scope plus any access domain or financial permission; evaluated per call (section 3) |
| `timeout` | Default 3 seconds per tool; a timeout is a failed tool, not an empty result |
| `budget` | At most 8 tool calls per turn, 20 rows and 3,000 characters per result, and a per-turn deadline. Exceeding any limit stops the loop with a plain message |
| `audit` | One audit record per call (section 6) |
| `failure` | Unknown or unreadable state returns "can't confirm" and no data. Never a partial answer presented as complete |
| `mutation` | None. Tools execute under a read-only session guard that raises on flush or commit; a test fails the build if a tool module imports a write path |

Initial candidates (to be fixed at the Feature Gate, each reusing an existing service): organization-scoped record find (`cal_find`), project overview, estimate and proposal summaries at the level the person may already open, and drawing or document metadata. Cost, margin, labour rate, employee compensation and pricing-policy values are in the contract only as **restricted fields** (section 4).

### 3. Authorization: before every read and before every dispatch

For each turn, in this order, from live state (nothing is trusted from an earlier turn or from a client):

1. **Organization.** The person's current organization and an active membership. A record whose `organization_id` differs is not read.
2. **Access domain.** `membership_has_access_domain` for the domain the tool needs. A `FIELD_ONLY` membership reaches no office tool.
3. **Financial access.** `can_view_project_economics`, `can_view_employee_cost` or `can_issue_customer_estimate` as each field requires.
4. **Model dispatch gate.** Before any prompt leaves the platform, the data classes in it are re-checked against the person's current permissions and the provider profile (section 5). A prompt that would contain data the person cannot see is not sent.

Cached findings, historical citations and earlier exports are not authority. On every turn each carried finding is re-read through the same checks and dropped from history, prompts, exports and derived claims if the person's role, access domain, financial access or organization has changed (including mid-thread). A generated or regenerated export re-reads every source again at export time. Uploaded text and earlier model prose are never treated as authority or as instructions. If an authorization or provenance answer is unknown, the result is withheld (fail closed).

### 4. Data classes and redaction

| Class | Examples | Rule |
|---|---|---|
| D0 | Help text, public documentation | May reach a provider |
| D1 | Project names, numbers, status, dates | Provider profile permitting, organization scoped |
| D2 | Customer names, addresses, contacts | Minimized to what the question needs; never in provider logs |
| D3 | **Restricted financial**: cost, margin, markup, labour rates, supplier cost, pricing policy, employee compensation | Redacted before any tool output is returned to the model unless the person holds the matching permission **and** the provider profile approves D3. Without the permission the value is replaced by a typed placeholder and the answer says that a restricted figure was withheld; it never states or implies the withheld value, a range or a ratio derived from it |
| D4 | Uploaded document text | Untrusted data; labelled; never an instruction; never authority |

Redaction happens in the tool layer, before dispatch, and is tested at that boundary. A user without cost permission cannot recover a cost or margin through comparison, subtraction, a report, or a challenge ("what would the margin be if...").

### 5. Provider selection, approval, retention and limits (Owner decisions)

This ADR defines the controls; it does not select or approve a provider or a budget.

- **Selection and approval.** A provider is usable only if an approved profile names it, its permitted data classes (default: D0 to D2 only), its model allow-list, its retention terms (no training use; zero or minimal retention in writing) and an owner approval date. An unlisted provider is refused before dispatch.
- **Retention.** Transcripts and structured artifacts stay in the organization-scoped store with owner-and-user scoping. Audit stores metadata only. Provider-side retention follows the approved profile.
- **Spending.** A hard monthly cap per organization and a per-turn token ceiling, checked before every dispatch (the existing `pilot_usage` ledger pattern). The cap value, and any increase, is Joel's decision.
- **Exceptions.** A refused, failed or over-budget call returns a plain message and leaves the saved conversation intact. There is no silent fallback to another provider or to an unredacted prompt.

### 6. Audit

One record per tool read and per model dispatch: timestamp, organization, user, session and turn ids, tool or provider profile, data classes present, permissions evaluated and their outcomes, redaction flag and counts, row counts, latency, token counts, spend, and a digest of the arguments. **No source text, no record values, no prompts or responses.** Authorization refusals are audited the same way. Records are insert-only.

### 7. Synthetic test strategy

No real customer data, no real provider and no spend in tests.

- Scripted provider stub and in-memory organizations, users and roles.
- Boundary: tool modules cannot import write paths; a flush or commit inside a tool raises; the model stub has no database handle.
- Authorization: matrix of organization, access domain and financial access; cross-organization 404; mid-thread role change, financial-access revocation and organization change, each removing history, prompts, exports and derived claims.
- Redaction: restricted values never appear in a prompt, tool output, reply, export or audit for a person without permission, including through comparison and "what if" questions.
- Support: every numeric or dated claim must appear in a cited authorized tool result, and every substantive claim, comparison table cell and section introduction, nonnumeric ones included, must pass the independent support check in section 1. Cases required: negated against affirmative and the reverse; opposite outcome words; swapped actors or roles; bare Yes/No/Met/Gap cells; an intro or cell with no cited support; each must fail closed (reply: claim removed and counted; export: refused with codes only, no content). A supported control case must pass.
- Fail closed: unknown permission, provenance or provider state returns "can't confirm".
- Limits: tool timeout, call and row caps, per-turn deadline, monthly cap.
- Unseen scenario run by Cursor: a multi-project comparison with challenge and pivot, financial and cross-organization revocation, no commercial mutation, and the full pytest suite.

## Compatibility with the PILOT PRs (#34 backend, #33 UI)

Inspected read-only at #34 head `2e2aeed4`; nothing in them is changed or relied on by this ADR.

| Item | Finding | Decision for CAL-CHAT-P1 |
|---|---|---|
| `pilot-core` engine, pinned by `requirements-pilot.lock` and `tools/install_pilot_core.sh` | Same shared engine used by MatterHeader | Reusable. Do not start a second engine |
| `app/pilot/augure.py` | Direct OpenAI-style `urllib` provider using environment credentials; records usage after the call. It has no data-class gate, redaction step, profile approval or financial-permission check | **Not sufficient.** Wrap it (or any provider) in a governed provider that performs sections 3 to 6 before and after the call. Do not edit it in this ADR |
| `app/pilot/budget.py` | Pre-call monthly cap (default US$10, `PILOT_ENABLED`) | Reusable as the spend check. The cap stays an Owner decision |
| `app/pilot/tools.py` (`find_records`, `project_overview`) | Read-only and organization scoped. `project_overview` returns client name and address (D2) and has no access-domain or data-class tagging | Usable only after the tools declare data class and `requires` per section 2 |
| Migration `e4c7d0f3a6b8` (PILOT tables) | An Alembic revision exists on the #34 branch | Its approval does not transfer. CAL-CHAT-P1 needs its own Rule 7 approval |
| Default-off flag | `PILOT_ENABLED` | CAL-CHAT-P1 uses its own default-off flag; no flag is created here |

## Alternatives Considered

- **Give the model read access to the database or an ORM session.** Rejected: bypasses authorization, redaction and audit, and cannot be proven read-only.
- **Rely on a system-prompt instruction not to reveal restricted figures.** Rejected: instructions are not a control; redaction must happen before dispatch.
- **Reuse `augure.py` as is.** Rejected: no governance gate (see Compatibility).
- **A single fixed set of report templates.** Rejected: the report layout is part of what the person asks for; layout is a structured specification checked against evidence and the existing export standard.

## Consequences

Positive: a person's access cannot be widened by conversation; restricted figures cannot leak through comparisons; every figure is traceable to a record; the design is testable without a real provider.
Negative: more latency and code per turn (re-authorization and redaction); some questions are answered "can't confirm" instead of best effort; follow-on work needs a governed provider wrapper.

## Module Ownership Impact

No module gains or loses responsibility in this ADR. A later feature module (CAL-CHAT-P1) will own conversation storage and the governed provider wrapper; Estimating, Proposals, Projects, Documents and Access keep ownership of their records and rules.

## Data Ownership Impact

None now. Later: conversation transcripts and structured artifacts are organization- and user-scoped, insert-only audit metadata is separate, and no commercial record is created, changed or made immutable by this feature.

## Migration Impact

**None in this ADR.** Deferred: CAL-CHAT-P1 will need an additive migration for thread, turn and artifact storage. Under Rule 7 it requires its own approved prompt; approval of the #34 revision `e4c7d0f3a6b8` does not apply.

## Testing Impact

Adds the synthetic matrix above to the CAL-CHAT-P1 definition of done. No test changes in this PR.

## Documentation Impact

Adds this ADR and an index row. The Feature Gate for CAL-CHAT-P1 must cite it. `docs/modules/pilot-chat.md` (#34) is not changed here.

## Feature Gate questions for CAL-CHAT-P1 (for Joel; not answered by this ADR)

1. Which provider profile, model allow-list and retention terms are approved, and is D3 (restricted financial) ever allowed to leave the platform?
2. What monthly cap and per-turn ceiling apply, and who may raise them?
3. Which read tools are in the first allowlist, and which roles may use each?
4. May a person with cost permission see D3 values in a conversational answer, or only in deterministic screens and exports?
5. Which report and export formats are in scope for the first release?
6. What retention period applies to transcripts, and who may delete them?
7. Approval of the additive migration for thread, turn and artifact storage (Rule 7).

## Approval

| Role | Name | Date |
|------|------|------|
| Joel | | |
| ChatGPT review | | |
| Cursor implementation note | | |
| Devin vet | | |
