"""PilotEngine: the multi-turn loop. The model proposes; the platform's services decide; receipts report.

Invariants (PILOT-003 section 5, A5):
* A mutating tool NEVER runs inside the model loop. It is parked as ``pending_confirmation`` and runs only when a human
  calls ``confirm`` (so text inside an uploaded document cannot trigger a write).
* Success is reported only from a VERIFIED receipt (the tool's own verify handler re-read the persisted records).
  What the model says about success is never evidence.
* The same idempotency key never executes twice.
* Permission is checked by the platform's callable, as the signed-in human, before and again at confirmation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from pilot_core.contracts import (
    Actor, AttachmentRef, ConfirmationRequest, ExecutionReceipt, Message, ModelProvider, PilotError,
    ProviderRequest, StreamEvent, ToolCall, R_DECLINED, R_DENIED, R_DUPLICATE, R_EXECUTED_UNVERIFIED, R_FAILED,
    R_PARTIAL, R_PENDING_CONFIRMATION, R_VERIFIED, R_INTERRUPTED,
)
from pilot_core.tools import PilotTool, ToolContext, ToolRegistry, validate_arguments

_NOT_DONE = "I could not confirm that this was done. "


@dataclass
class TurnResult:
    session_id: str
    reply_text: str = ""
    receipts: List[ExecutionReceipt] = field(default_factory=list)
    confirmations: List[ConfirmationRequest] = field(default_factory=list)
    notices: List[str] = field(default_factory=list)   # plain statements the UI must show beside the reply
    usage_input_tokens: int = 0
    usage_output_tokens: int = 0


class PilotEngine:
    def __init__(self, provider: ModelProvider, store, registry: ToolRegistry, *, model: str, system_prompt: str,
                 services: Optional[Mapping[str, Any]] = None, audit: Optional[Callable[[Dict[str, Any]], None]] = None,
                 budget_check: Optional[Callable[[Actor], None]] = None, max_steps: int = 6):
        self.provider, self.store, self.registry = provider, store, registry
        self.model, self.system_prompt = model, system_prompt
        self.services = dict(services or {})
        self._audit = audit or (lambda event: None)
        self._budget_check = budget_check or (lambda actor: None)   # raises PilotError when the platform budget is spent
        self.max_steps = max_steps

    # ---------------------------------------------------------------- public API
    def run_turn(self, actor: Actor, session_id: str, user_text: str,
                 attachments: Sequence[AttachmentRef] = ()) -> TurnResult:
        self._require_session(actor, session_id)
        self.store.append_message(actor, session_id, Message(role="user", content=user_text,
                                                             attachments=tuple(attachments)))
        return self._loop(actor, session_id, tuple(attachments))

    def resume(self, actor: Actor, session_id: str) -> TurnResult:
        """Let the model continue after a confirmation or decline has added its receipt to the history."""
        self._require_session(actor, session_id)
        return self._loop(actor, session_id, ())

    def confirm(self, actor: Actor, session_id: str, tool_call_id: str, approved: bool) -> ExecutionReceipt:
        self._require_session(actor, session_id)
        row = self.store.get_tool_call(actor, session_id, tool_call_id)
        if row is None:
            raise PilotError("That request is no longer available.", "unknown_tool_call")
        call: ToolCall = row["call"]
        tool = self.registry.get(call.name)
        if tool is None:
            raise PilotError("That action is no longer available.", "unknown_tool")
        key = row["idempotency_key"]
        if not approved:
            if not self.store.claim_tool_call(actor, session_id, tool_call_id, R_PENDING_CONFIRMATION, R_DECLINED):
                raise PilotError("That request was already answered.", "already_answered")
            receipt = ExecutionReceipt(call.id, tool.name, R_DECLINED, "Nothing was changed.", idempotency_key=key)
            self._finish(actor, session_id, call, tool, receipt)
            return receipt
        # Single winner: a double press or a retry finds the status already moved and cannot execute again.
        claimed = (self.store.claim_tool_call(actor, session_id, tool_call_id, R_PENDING_CONFIRMATION, "executing")
                   or self.store.claim_tool_call(actor, session_id, tool_call_id, R_INTERRUPTED, "executing"))
        if not claimed:
            prior = self.store.get_tool_call(actor, session_id, tool_call_id) or {}
            if prior.get("status") in (R_PENDING_CONFIRMATION, R_INTERRUPTED):
                # Still waiting, so the claim was refused because the same idempotency key is already running or done.
                dup = ExecutionReceipt(call.id, tool.name, R_DUPLICATE,
                                       "This was already done or is already running; nothing was run again.",
                                       idempotency_key=key)
                if self.store.claim_tool_call(actor, session_id, tool_call_id, prior["status"], R_DUPLICATE):
                    self._finish_claimed(actor, session_id, call, tool, dup)
                return dup
            return prior.get("receipt") or ExecutionReceipt(call.id, tool.name, R_DUPLICATE,
                                                            "This was already answered; nothing was run again.",
                                                            idempotency_key=key)
        ctx = ToolContext(actor, session_id, self._attachments(actor, session_id), self.services)
        if not tool.permission(actor, call.arguments):   # re-checked at the moment of action
            receipt = ExecutionReceipt(call.id, tool.name, R_DENIED, "Your account is not permitted to do this.",
                                       idempotency_key=key)
        else:
            earlier = self.store.find_by_idempotency_key(actor, key)
            if earlier is not None and earlier["call"].id != call.id:
                receipt = ExecutionReceipt(call.id, tool.name, R_DUPLICATE,
                                           "This was already done or is already running; nothing was run again.",
                                           records=getattr(earlier.get("receipt"), "records", ()),
                                           idempotency_key=key)
            else:
                receipt = self._execute_and_verify(tool, ctx, call, key)
        self._finish(actor, session_id, call, tool, receipt)
        return receipt

    def recover_interrupted(self, older_than_iso: str = "", tenant_id: str = "") -> List[ExecutionReceipt]:
        """A5: settle calls left ``executing`` by a crash or restart. Never re-executes. The tool's ``verify`` handler is
        run with an empty output (``output == {}``; it must find its records from the arguments and idempotency key):
        records found and complete -> verified; some -> partial (human review); none -> ``interrupted`` (the person may
        confirm again, which is safe because nothing was saved); verify unavailable -> executed_unverified."""
        out: List[ExecutionReceipt] = []
        for row in self.store.list_tool_calls_by_status("executing", older_than_iso, tenant_id):
            call: ToolCall = row["call"]
            actor = Actor(user_id=row["user_id"], display_name="", tenant_id=row["tenant_id"],
                          scope_id=row.get("scope_id") or "")
            tool = self.registry.get(call.name)
            key = row["idempotency_key"]
            if tool is None or tool.verify is None:
                receipt = ExecutionReceipt(call.id, call.name, R_EXECUTED_UNVERIFIED,
                                           "This was interrupted and I could not confirm whether it was saved.",
                                           idempotency_key=key)
            else:
                ctx = ToolContext(actor, row["session_id"], self._attachments(actor, row["session_id"]), self.services)
                try:
                    check = tool.verify(ctx, call.arguments, {})
                except Exception:   # noqa: BLE001
                    check = None
                if check is None:
                    receipt = ExecutionReceipt(call.id, call.name, R_EXECUTED_UNVERIFIED,
                                               "This was interrupted and I could not confirm whether it was saved.",
                                               idempotency_key=key)
                elif check.ok and not check.partial:
                    receipt = ExecutionReceipt(call.id, call.name, R_VERIFIED,
                                               "This finished before the interruption and the saved result is confirmed.",
                                               records=check.records, idempotency_key=key)
                elif check.records:
                    receipt = ExecutionReceipt(call.id, call.name, R_PARTIAL,
                                               "Only part of this was saved before the interruption.",
                                               records=check.records, problems=check.problems, idempotency_key=key)
                else:
                    receipt = ExecutionReceipt(call.id, call.name, R_INTERRUPTED,
                                               "This was interrupted before anything was saved. You can confirm it again.",
                                               idempotency_key=key)
            # Another worker may have settled it meanwhile: only the one that moves the status writes the record.
            if self.store.claim_tool_call(actor, row["session_id"], call.id, "executing", receipt.status):
                self._finish_claimed(actor, row["session_id"], call, tool or _Unknown(call.name), receipt)
                out.append(receipt)
        return out

    def stream_turn(self, actor: Actor, session_id: str, user_text: str,
                    attachments: Sequence[AttachmentRef] = ()) -> Iterator[StreamEvent]:
        """Event contract for the UI (SSE). V0.1 runs the turn synchronously then emits events; true token streaming
        arrives with the provider ``stream`` implementations (D6), with no change to these event types."""
        try:
            result = self.run_turn(actor, session_id, user_text, attachments)
        except PilotError as exc:
            yield StreamEvent("error", {"code": exc.code, "message": str(exc)})
            return
        if result.reply_text:
            yield StreamEvent("delta", {"text": result.reply_text})
        for receipt in result.receipts:
            yield StreamEvent("receipt", receipt.as_dict())
        for conf in result.confirmations:
            yield StreamEvent("confirmation", {"tool_call_id": conf.tool_call_id, "tool": conf.tool, "title": conf.title,
                                               "preview": dict(conf.preview)})
        for notice in result.notices:
            yield StreamEvent("notice", {"text": notice})
        yield StreamEvent("done", {"session_id": session_id})

    # ---------------------------------------------------------------- internals
    def _require_session(self, actor: Actor, session_id: str) -> None:
        if self.store.get_session(actor, session_id) is None:
            raise PilotError("That conversation could not be found.", "no_session")

    def _attachments(self, actor: Actor, session_id: str) -> Tuple[AttachmentRef, ...]:
        out: List[AttachmentRef] = []
        for m in self.store.list_messages(actor, session_id):
            out.extend(m.attachments)
        return tuple(out)

    def _loop(self, actor: Actor, session_id: str, attachments: Tuple[AttachmentRef, ...]) -> TurnResult:
        result = TurnResult(session_id)
        for _ in range(self.max_steps):
            self._budget_check(actor)
            history = tuple(self.store.list_messages(actor, session_id))
            response = self.provider.complete(ProviderRequest(model=self.model, system=self.system_prompt,
                                                              messages=history, tools=self.registry.specs_for(actor)))
            result.usage_input_tokens += response.usage.input_tokens
            result.usage_output_tokens += response.usage.output_tokens
            assistant = self.store.append_message(actor, session_id, response.message)
            if not assistant.tool_calls:
                result.reply_text = assistant.content
                break
            parked = False
            for call in assistant.tool_calls:
                receipt, conf = self._handle_call(actor, session_id, call, attachments)
                result.receipts.append(receipt)
                if conf is not None:
                    result.confirmations.append(conf)
                    parked = True
                self.store.append_message(actor, session_id, Message(role="tool", tool_call_id=call.id,
                                                                     content=json.dumps(receipt.as_dict())))
            if parked:   # a human must answer before anything else happens
                result.reply_text = assistant.content
                break
        else:
            result.notices.append("I stopped before finishing because the conversation needed too many steps.")
        result.notices.extend(self._notices(result.receipts))
        return result

    def _handle_call(self, actor: Actor, session_id: str, call: ToolCall,
                     attachments: Tuple[AttachmentRef, ...]) -> Tuple[ExecutionReceipt, Optional[ConfirmationRequest]]:
        tool = self.registry.get(call.name)
        if tool is None:
            r = ExecutionReceipt(call.id, call.name, R_FAILED, "That action does not exist.")
            self.store.record_tool_call(actor, session_id, call, R_FAILED, "", r)
            return r, None
        problems = validate_arguments(tool.input_schema, call.arguments)
        if problems:
            r = ExecutionReceipt(call.id, tool.name, R_FAILED, "More information is needed before this can be done.",
                                 problems=tuple(problems))
            self.store.record_tool_call(actor, session_id, call, R_FAILED, "", r)
            return r, None
        if not tool.permission(actor, call.arguments):
            r = ExecutionReceipt(call.id, tool.name, R_DENIED, "Your account is not permitted to do this.")
            self.store.record_tool_call(actor, session_id, call, R_DENIED, "", r)
            self._audit({"event": tool.audit_event or tool.name, "status": R_DENIED, "user_id": actor.user_id,
                         "tenant_id": actor.tenant_id, "initiated_via": actor.initiated_via})
            return r, None
        ctx = ToolContext(actor, session_id, attachments, self.services)
        if tool.mutating:
            key = tool.idempotency_key(actor, call.arguments)
            earlier = self.store.find_by_idempotency_key(actor, key)
            if earlier is not None:
                r = ExecutionReceipt(call.id, tool.name, R_DUPLICATE, "This was already done or is already running; nothing was run again.",
                                     records=getattr(earlier.get("receipt"), "records", ()), idempotency_key=key)
                self.store.record_tool_call(actor, session_id, call, R_DUPLICATE, key, r)
                return r, None
            conf = ConfirmationRequest(call.id, tool.name, tool.description, dict(tool.preview(ctx, call.arguments)), key)
            r = ExecutionReceipt(call.id, tool.name, R_PENDING_CONFIRMATION, "Waiting for your confirmation.",
                                 idempotency_key=key)
            self.store.record_tool_call(actor, session_id, call, R_PENDING_CONFIRMATION, key, r)
            return r, conf
        r = self._execute_and_verify(tool, ctx, call, "")
        self.store.record_tool_call(actor, session_id, call, r.status, "", r)
        return r, None

    def _execute_and_verify(self, tool: PilotTool, ctx: ToolContext, call: ToolCall, key: str) -> ExecutionReceipt:
        try:
            output = dict(tool.execute(ctx, call.arguments))
        except PilotError as exc:
            return ExecutionReceipt(call.id, tool.name, R_FAILED, str(exc), idempotency_key=key)
        except Exception:   # noqa: BLE001 - never leak system wording; the audit record keeps the type
            self._audit({"event": tool.audit_event or tool.name, "status": "exception", "tool": tool.name})
            return ExecutionReceipt(call.id, tool.name, R_FAILED,
                                    "This did not finish and nothing is reported as done.", idempotency_key=key)
        if tool.verify is None:   # read-only tools only (mutating tools cannot be built without verify)
            return ExecutionReceipt(call.id, tool.name, R_VERIFIED, str(output.get("summary", "Done.")),
                                    idempotency_key=key, sources=tuple(output.get("sources", ())))
        try:
            check = tool.verify(ctx, call.arguments, output)
        except Exception:   # noqa: BLE001
            return ExecutionReceipt(call.id, tool.name, R_EXECUTED_UNVERIFIED,
                                    "This ran, but I could not confirm the saved result.", idempotency_key=key)
        if check.ok and not check.partial:
            return ExecutionReceipt(call.id, tool.name, R_VERIFIED, str(output.get("summary", "Done and confirmed.")),
                                    records=check.records, idempotency_key=key,
                                    sources=tuple(output.get("sources", ())))
        status = R_PARTIAL if (check.partial and check.records) else R_FAILED
        return ExecutionReceipt(call.id, tool.name, status,
                                "Only part of this was completed." if status == R_PARTIAL
                                else "The saved result did not match what was requested.",
                                records=check.records, problems=check.problems, idempotency_key=key)

    def _finish(self, actor: Actor, session_id: str, call: ToolCall, tool: PilotTool, receipt: ExecutionReceipt) -> None:
        self.store.claim_tool_call(actor, session_id, call.id, "executing", receipt.status)
        self._finish_claimed(actor, session_id, call, tool, receipt)

    def _finish_claimed(self, actor: Actor, session_id: str, call: ToolCall, tool: PilotTool,
                        receipt: ExecutionReceipt) -> None:
        self.store.record_tool_call(actor, session_id, call, receipt.status, receipt.idempotency_key, receipt)
        self.store.append_message(actor, session_id, Message(role="tool", tool_call_id=call.id,
                                                             content=json.dumps(receipt.as_dict())))
        self._audit({"event": tool.audit_event or tool.name, "status": receipt.status, "user_id": actor.user_id,
                     "tenant_id": actor.tenant_id, "scope_id": actor.scope_id, "initiated_via": actor.initiated_via,
                     "idempotency_key": receipt.idempotency_key, "tool_call_id": call.id})

    @staticmethod
    def _notices(receipts: Sequence[ExecutionReceipt]) -> List[str]:
        out = []
        for r in receipts:
            if r.status in (R_FAILED, R_EXECUTED_UNVERIFIED, R_PARTIAL, R_DENIED):
                out.append(_NOT_DONE + r.summary)
        return out


class _Unknown:
    """Stand-in when a recorded tool is no longer registered (only its name is needed for the audit event)."""
    def __init__(self, name: str) -> None:
        self.name, self.audit_event = name, ""
