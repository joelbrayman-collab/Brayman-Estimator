"""Scripted provider for Practice demos — uses pilot_core.engine with deterministic tool proposals."""

from __future__ import annotations

from typing import Iterator, List

from pilot_core.contracts import Message, ProviderRequest, ProviderResponse, StreamEvent, ToolCall, Usage


class DemoPilotProvider:
    """Proposes demo_start_estimate when the user attached files; otherwise a helpful reply."""

    provider_name = "demo_scripted"
    supports_streaming = False

    def __init__(self):
        self.requests: List[ProviderRequest] = []
        self.session_id: str = ""

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        self.requests.append(request)
        last_user = ""
        has_attachments = False
        for msg in reversed(request.messages):
            if msg.role == "user":
                last_user = msg.content or ""
                has_attachments = bool(msg.attachments)
                break
        if has_attachments or ("plan" in last_user.lower() or "estimate" in last_user.lower()):
            import uuid

            call_id = "tc-" + uuid.uuid4().hex
            return ProviderResponse(
                message=Message(
                    role="assistant",
                    content="I reviewed what you uploaded. I can start the estimating workflow when you confirm.",
                    tool_calls=(
                        ToolCall(call_id, "demo_start_estimate", {"session_id": self.session_id}),
                    ),
                ),
                model=request.model,
                usage=Usage(12, 8),
                finish_reason="tool_calls",
            )
        text = (
            "I'm here to help you work. Ask a question, attach files, or tell me what you need done. "
            "I won't change anything without your confirmation."
        )
        if "find" in last_user.lower() or "where" in last_user.lower():
            text = "Tell me what you are looking for — a matter, project, estimate, or document — and I will open the right record."
        return ProviderResponse(message=Message(role="assistant", content=text), model=request.model, usage=Usage(8, 6))

    def stream(self, request: ProviderRequest) -> Iterator[StreamEvent]:
        response = self.complete(request)
        yield StreamEvent("delta", {"text": response.message.content})
        if response.message.tool_calls:
            for tc in response.message.tool_calls:
                yield StreamEvent("confirmation", {"tool_call_id": tc.id, "tool": tc.name, "title": "Confirm action"})
        yield StreamEvent("done", {})