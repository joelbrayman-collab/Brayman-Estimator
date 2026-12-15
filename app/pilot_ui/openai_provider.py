"""Practice PILOT provider via OpenAI Responses API (Augure transport can replace this)."""

from __future__ import annotations

import json
import os
from typing import Any, Iterator, List

from openai import OpenAI
from pilot_core.contracts import Message, ProviderRequest, ProviderResponse, StreamEvent, ToolCall, Usage


def _to_input(messages) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "user":
            items.append({"role": "user", "content": m.content})
        elif m.role == "assistant":
            if m.content:
                items.append({"role": "assistant", "content": m.content})
            for c in m.tool_calls:
                items.append(
                    {
                        "type": "function_call",
                        "call_id": c.id,
                        "name": c.name,
                        "arguments": json.dumps(dict(c.arguments)),
                    }
                )
        elif m.role == "tool":
            items.append({"type": "function_call_output", "call_id": m.tool_call_id, "output": m.content})
    return items


def _to_tools(specs) -> list[dict[str, Any]]:
    return [
        {"type": "function", "name": t.name, "description": t.description, "parameters": dict(t.input_schema)}
        for t in specs
    ]


class OpenAIPilotProvider:
    provider_name = "openai_responses"
    supports_streaming = False
    external_dispatch = True

    def __init__(self, *, model: str | None = None, client: Any = None) -> None:
        self._model = (model or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini").strip()
        self._client = client

    def _client_or_raise(self) -> OpenAI:
        if self._client is not None:
            return self._client
        key = (os.environ.get("OPENAI_API_KEY") or "").strip()
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not configured for PILOT.")
        return OpenAI(api_key=key)

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        client = self._client_or_raise()
        kwargs: dict[str, Any] = {
            "model": request.model or self._model,
            "instructions": request.system,
            "input": _to_input(request.messages),
            "store": False,
        }
        tools = _to_tools(request.tools)
        if tools:
            kwargs["tools"] = tools
        response = client.responses.create(**kwargs)
        text_parts: List[str] = []
        calls: List[ToolCall] = []
        for item in response.output or []:
            if getattr(item, "type", None) == "message":
                for part in getattr(item, "content", []) or []:
                    if getattr(part, "type", None) == "output_text":
                        text_parts.append(str(getattr(part, "text", "") or ""))
            elif getattr(item, "type", None) == "function_call":
                try:
                    args = json.loads(getattr(item, "arguments", None) or "{}")
                except ValueError:
                    args = {}
                calls.append(
                    ToolCall(
                        str(getattr(item, "call_id", "") or ""),
                        str(getattr(item, "name", "") or ""),
                        args if isinstance(args, dict) else {},
                    )
                )
        usage = getattr(response, "usage", None)
        in_tok = int(getattr(usage, "input_tokens", 0) or 0)
        out_tok = int(getattr(usage, "output_tokens", 0) or 0)
        return ProviderResponse(
            message=Message(role="assistant", content="".join(text_parts), tool_calls=tuple(calls)),
            model=str(getattr(response, "model", None) or kwargs["model"]),
            usage=Usage(in_tok, out_tok),
            finish_reason="tool_calls" if calls else "stop",
        )

    def stream(self, request: ProviderRequest) -> Iterator[StreamEvent]:
        yield StreamEvent("delta", {"text": self.complete(request).message.content})
        yield StreamEvent("done", {})