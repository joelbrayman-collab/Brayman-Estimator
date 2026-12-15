"""PILOT contracts V1. Pure data and protocols; no application imports, no storage, no network.

Everything a platform adapter or the frontend relies on is defined here. Changing a field is a contract change and
needs a CONTRACT_VERSION bump agreed with GPT.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Mapping, Optional, Protocol, Tuple

ROLES = ("system", "user", "assistant", "tool")

# Receipt statuses. Only VERIFIED means the persisted records were re-read and match the request.
R_VERIFIED = "verified"
R_EXECUTED_UNVERIFIED = "executed_unverified"   # ran, but verification could not confirm it: never reported as success
R_PARTIAL = "partial"
R_FAILED = "failed"
R_DENIED = "denied"                             # permission refused by the platform's own service layer
R_PENDING_CONFIRMATION = "pending_confirmation"
R_DUPLICATE = "duplicate"                       # same idempotency key already verified; nothing was run again
R_DECLINED = "declined"                         # the person said no
R_INTERRUPTED = "interrupted"                   # execution was cut off and recovery found nothing saved; safe to confirm again
RECEIPT_STATUSES = (R_VERIFIED, R_EXECUTED_UNVERIFIED, R_PARTIAL, R_FAILED, R_DENIED, R_PENDING_CONFIRMATION,
                    R_DUPLICATE, R_DECLINED, R_INTERRUPTED)


class PilotError(Exception):
    """An error whose message is safe and plain enough to show a person (no provider or system wording)."""

    def __init__(self, message: str, code: str = "pilot_error"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Actor:
    """The authenticated human. PILOT never acts as itself. ``scope_id`` is the matter (MatterHeader) or project/None."""

    user_id: str
    display_name: str
    tenant_id: str            # firm_id (MatterHeader) or organization_id (CalibraytAI)
    scope_id: Optional[str] = None
    initiated_via: str = "pilot"


@dataclass(frozen=True)
class AttachmentRef:
    """A reference, never bytes. ``store_ref`` is opaque to the core; the platform resolves it under its own authorization."""

    id: str
    filename: str
    media_type: str
    size_bytes: int
    store_ref: str


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: Mapping[str, Any]


@dataclass(frozen=True)
class Message:
    role: str
    content: str = ""
    tool_calls: Tuple[ToolCall, ...] = ()
    tool_call_id: str = ""
    attachments: Tuple[AttachmentRef, ...] = ()
    message_id: str = ""
    seq: int = 0
    created_at: str = ""

    def __post_init__(self):
        if self.role not in ROLES:
            raise ValueError("unknown role %r" % (self.role,))


@dataclass(frozen=True)
class ToolSpec:
    """What the model is shown about a tool. Nothing about permissions or handlers."""

    name: str
    description: str
    input_schema: Mapping[str, Any]


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class ProviderRequest:
    """Backward-compatible superset of governed_model.types.ProviderRequest (adds messages and tools)."""

    model: str
    system: str
    messages: Tuple[Message, ...]
    tools: Tuple[ToolSpec, ...] = ()
    max_output_tokens: int = 2000
    timeout_seconds: float = 60.0
    stream: bool = False


@dataclass(frozen=True)
class ProviderResponse:
    message: Message                     # role == "assistant"; may carry tool_calls
    model: str
    usage: Usage = Usage()
    finish_reason: str = "stop"          # stop | tool_calls | length | error


@dataclass(frozen=True)
class StreamEvent:
    """type: delta (text) | tool_call | receipt | confirmation | done | error. Same names on the wire (SSE)."""

    type: str
    data: Mapping[str, Any] = field(default_factory=dict)


class ModelProvider(Protocol):
    provider_name: str
    supports_streaming: bool

    def complete(self, request: ProviderRequest) -> ProviderResponse: ...

    def stream(self, request: ProviderRequest) -> Iterator[StreamEvent]: ...


@dataclass(frozen=True)
class RecordRef:
    """A persisted application record the receipt vouches for, with a link the UI can open."""

    kind: str
    id: str
    url: str = ""
    label: str = ""


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    records: Tuple[RecordRef, ...] = ()
    problems: Tuple[str, ...] = ()
    partial: bool = False


@dataclass(frozen=True)
class ExecutionReceipt:
    tool_call_id: str
    tool: str
    status: str
    summary: str
    records: Tuple[RecordRef, ...] = ()
    problems: Tuple[str, ...] = ()
    idempotency_key: str = ""
    sources: Tuple[str, ...] = ()

    def __post_init__(self):
        if self.status not in RECEIPT_STATUSES:
            raise ValueError("unknown receipt status %r" % (self.status,))

    def as_dict(self) -> Dict[str, Any]:
        return {
            "tool_call_id": self.tool_call_id, "tool": self.tool, "status": self.status, "summary": self.summary,
            "records": [r.__dict__ for r in self.records], "problems": list(self.problems),
            "idempotency_key": self.idempotency_key, "sources": list(self.sources),
        }


@dataclass(frozen=True)
class ConfirmationRequest:
    """Shown to the person before any mutating tool runs. ``preview`` is built by the tool from real data, not the model."""

    tool_call_id: str
    tool: str
    title: str
    preview: Mapping[str, Any]
    idempotency_key: str


class ConversationStore(Protocol):
    """Platform-supplied storage. Every method is scoped by ``actor``; a store must never return another tenant's or
    another user's rows. Tool-call rows carry the idempotency key and the receipt."""

    def create_session(self, actor: Actor, title: str = "") -> str: ...
    def get_session(self, actor: Actor, session_id: str) -> Optional[Dict[str, Any]]: ...
    def list_sessions(self, actor: Actor, limit: int = 50) -> List[Dict[str, Any]]: ...
    def append_message(self, actor: Actor, session_id: str, message: Message) -> Message: ...
    def list_messages(self, actor: Actor, session_id: str) -> List[Message]: ...
    def record_tool_call(self, actor: Actor, session_id: str, call: ToolCall, status: str, idempotency_key: str,
                         receipt: Optional[ExecutionReceipt] = None) -> None: ...
    def get_tool_call(self, actor: Actor, session_id: str, tool_call_id: str) -> Optional[Dict[str, Any]]: ...
    def find_by_idempotency_key(self, actor: Actor, key: str) -> Optional[Dict[str, Any]]: ...
    def claim_tool_call(self, actor: Actor, session_id: str, tool_call_id: str, from_status: str,
                        to_status: str) -> bool:
        """Atomic compare-and-set of a tool call's status. True only for the one caller that made the change; this is
        what stops a double press or a retried confirmation from executing a mutating tool twice."""
        ...
    def list_tool_calls_by_status(self, status: str, older_than_iso: str = "", tenant_id: str = "") -> List[Dict[str, Any]]:
        """System-level (recovery job) read: rows hold call, status, idempotency_key, receipt, tenant_id, session_id,
        user_id, scope_id, updated_at."""
        ...
    def delete_session(self, actor: Actor, session_id: str) -> bool: ...
