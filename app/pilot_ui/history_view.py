"""Rebuild confirmation/receipt UI state when resuming a saved PILOT session (shared with MatterHeader)."""

from __future__ import annotations

from typing import Any, Dict, List

from pilot_core.contracts import Actor, Message, R_INTERRUPTED, R_PENDING_CONFIRMATION, R_VERIFIED
from pilot_core.tools import ToolContext, ToolRegistry

from app.pilot_ui.serializers import message_json


def session_messages_for_ui(
    store,
    actor: Actor,
    session_id: str,
    registry: ToolRegistry,
    messages: List[Message],
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for msg in messages:
        receipt = None
        confirmation = None
        if msg.role == "assistant" and msg.tool_calls:
            for call in msg.tool_calls:
                row = store.get_tool_call(actor, session_id, call.id)
                if not row:
                    continue
                status = row.get("status") or ""
                if status == R_PENDING_CONFIRMATION:
                    tool = registry.get(call.name)
                    preview: Dict[str, Any] = {}
                    if tool is not None:
                        ctx = ToolContext(actor, session_id, (), {})
                        try:
                            preview = dict(tool.preview(ctx, call.arguments))
                        except Exception:  # noqa: BLE001
                            preview = {}
                    confirmation = {
                        "tool_call_id": call.id,
                        "tool": call.name,
                        "title": tool.description if tool else call.name,
                        "preview": preview,
                    }
                rec = row.get("receipt")
                if rec is not None and rec.status in (R_VERIFIED, R_INTERRUPTED):
                    receipt = rec
        row = message_json(msg, receipt=receipt)
        if confirmation:
            row["confirmation"] = confirmation
        out.append(row)
    return out