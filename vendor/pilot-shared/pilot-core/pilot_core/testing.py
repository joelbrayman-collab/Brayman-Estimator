"""Test doubles shared with the frontend team: a scripted provider so no real model is ever called in tests."""

from __future__ import annotations

from typing import Iterator, List, Sequence

from pilot_core.contracts import Message, ProviderRequest, ProviderResponse, StreamEvent, ToolCall, Usage


class ScriptedProvider:
    """Replies with a fixed script of assistant messages, one per call. Records every request it received."""

    provider_name = "scripted"
    supports_streaming = False

    def __init__(self, script: Sequence[Message]):
        self._script: List[Message] = list(script)
        self.requests: List[ProviderRequest] = []

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        self.requests.append(request)
        message = self._script.pop(0) if self._script else Message(role="assistant", content="(no more script)")
        return ProviderResponse(message=message, model=request.model, usage=Usage(10, 5),
                                finish_reason="tool_calls" if message.tool_calls else "stop")

    def stream(self, request: ProviderRequest) -> Iterator[StreamEvent]:
        response = self.complete(request)
        yield StreamEvent("delta", {"text": response.message.content})
        yield StreamEvent("done", {})


def say(text: str) -> Message:
    return Message(role="assistant", content=text)


def call(call_id: str, tool_name: str, /, **arguments) -> Message:
    return Message(role="assistant", content="", tool_calls=(ToolCall(call_id, tool_name, arguments),))
