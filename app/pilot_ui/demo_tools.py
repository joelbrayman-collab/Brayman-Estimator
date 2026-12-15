"""Practice-only demo tools for PILOT visual acceptance (never registered on Production)."""

from __future__ import annotations

from pilot_core.contracts import Actor, RecordRef, VerificationResult
from pilot_core.tools import PilotTool, ToolContext, ToolRegistry


def _idem(actor: Actor, args) -> str:
    sid = str(args.get("session_id") or "")
    return f"demo-estimate:{actor.tenant_id}:{actor.user_id}:{sid}"


def _preview(ctx: ToolContext, args) -> dict:
    names = [a.filename for a in ctx.attachments] or ["(no file)"]
    return {
        "title": "Create project and start estimate",
        "summary": "New project from uploaded plan",
        "details": [
            f"Attachments: {', '.join(names)}",
            "Duplicate customer check will run before create (demo).",
        ],
    }


def _execute(ctx: ToolContext, args) -> dict:
    return {"project_id": "demo-proj-1", "estimate_id": "demo-est-1"}


def _verify(ctx: ToolContext, args, output) -> VerificationResult:
    return VerificationResult(
        ok=True,
        records=(
            RecordRef(
                kind="estimate",
                id=output.get("estimate_id", "demo-est-1"),
                url="/guided/",
                label="Open estimate (demo)",
            ),
        ),
    )


def register_demo_tools(registry: ToolRegistry) -> None:
    registry.register(
        PilotTool(
            name="demo_start_estimate",
            description="Start a project and estimate from uploaded plans (demo only).",
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {"session_id": {"type": "string"}},
                "required": ["session_id"],
            },
            output_schema={"type": "object"},
            execute=_execute,
            verify=_verify,
            preview=_preview,
            idempotency_key=_idem,
            mutating=True,
            requires_confirmation=True,
            audit_event="pilot.demo_start_estimate",
        )
    )