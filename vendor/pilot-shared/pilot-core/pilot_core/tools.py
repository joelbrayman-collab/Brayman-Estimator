"""PilotTool contract and registry. A tool wraps an EXISTING canonical application service; it holds no business logic."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from pilot_core.contracts import Actor, AttachmentRef, PilotError, ToolSpec, VerificationResult

_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "object": dict, "array": (list, tuple)}


@dataclass(frozen=True)
class ToolContext:
    actor: Actor
    session_id: str
    attachments: Tuple[AttachmentRef, ...] = ()
    services: Mapping[str, Any] = field(default_factory=dict)   # platform-supplied handles; the core never inspects them


@dataclass(frozen=True)
class PilotTool:
    name: str
    description: str
    input_schema: Mapping[str, Any]
    output_schema: Mapping[str, Any]
    execute: Callable[[ToolContext, Mapping[str, Any]], Mapping[str, Any]]
    # The platform's own permission test (its service layer), called with the human actor. Never an AI instruction.
    permission: Callable[[Actor, Mapping[str, Any]], bool] = lambda actor, args: True
    mutating: bool = False
    requires_confirmation: bool = False
    # Mutating tools only: how to build the key that makes a retry safe, the human-readable preview, and the check
    # that re-reads the persisted records.
    idempotency_key: Optional[Callable[[Actor, Mapping[str, Any]], str]] = None
    preview: Optional[Callable[[ToolContext, Mapping[str, Any]], Mapping[str, Any]]] = None
    verify: Optional[Callable[[ToolContext, Mapping[str, Any], Mapping[str, Any]], VerificationResult]] = None
    audit_event: str = ""
    visible_to: Callable[[Actor], bool] = lambda actor: True

    def __post_init__(self):
        if self.mutating:
            missing = [n for n, v in (("requires_confirmation", self.requires_confirmation),
                                      ("idempotency_key", self.idempotency_key), ("preview", self.preview),
                                      ("verify", self.verify), ("audit_event", self.audit_event)) if not v]
            if missing:
                raise ValueError("mutating tool %s must define: %s" % (self.name, ", ".join(missing)))

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.input_schema)


class ToolRegistry:
    def __init__(self):
        self._tools: Dict[str, PilotTool] = {}

    def register(self, tool: PilotTool) -> None:
        if tool.name in self._tools:
            raise ValueError("duplicate tool %s" % tool.name)
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[PilotTool]:
        return self._tools.get(name)

    def specs_for(self, actor: Actor) -> Tuple[ToolSpec, ...]:
        return tuple(t.spec() for t in self._tools.values() if t.visible_to(actor))

    def names(self) -> List[str]:
        return sorted(self._tools)


def validate_arguments(schema: Mapping[str, Any], args: Mapping[str, Any]) -> List[str]:
    """Small JSON-schema subset: required, properties.type, additionalProperties=false. Returns plain problems."""
    problems: List[str] = []
    props = schema.get("properties", {})
    for key in schema.get("required", []):
        if key not in args or args[key] in (None, ""):
            problems.append("Missing information: %s" % key)
    for key, value in args.items():
        if key not in props:
            if schema.get("additionalProperties") is False:
                problems.append("Unexpected field: %s" % key)
            continue
        want = props[key].get("type")
        if want in _TYPES and not isinstance(value, _TYPES[want]):
            problems.append("%s should be %s" % (key, want))
        if want == "integer" and isinstance(value, bool):
            problems.append("%s should be integer" % key)
    return problems


__all__ = ["PilotTool", "ToolContext", "ToolRegistry", "validate_arguments", "PilotError"]
