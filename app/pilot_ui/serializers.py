"""JSON serializers for PILOT_CONTRACTS_V1 section 10."""

from __future__ import annotations

from typing import Any, Dict, List

from pilot_core.contracts import ExecutionReceipt, Message


def message_json(msg: Message, *, receipt: ExecutionReceipt | None = None) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "id": msg.message_id or "",
        "seq": msg.seq,
        "role": msg.role,
        "content": msg.content,
        "tool_calls": [
            {"id": tc.id, "name": tc.name, "arguments": dict(tc.arguments)} for tc in msg.tool_calls
        ],
        "attachments": [
            {
                "id": a.id,
                "filename": a.filename,
                "media_type": a.media_type,
                "size_bytes": a.size_bytes,
                "store_ref": a.store_ref,
            }
            for a in msg.attachments
        ],
    }
    if receipt:
        row["receipt"] = receipt.as_dict()
    return row


def sessions_brief(rows: List[dict]) -> List[dict]:
    return [
        {"id": r["id"], "title": r.get("title") or "Conversation", "updated_at": r.get("updated_at")}
        for r in rows
    ]