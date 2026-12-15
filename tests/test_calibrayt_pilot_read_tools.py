"""CalibraytAI PILOT read tools — synthetic service only."""

from __future__ import annotations

from app.calibrayt_pilot.read_tools import build_read_tools
from pilot_core import Actor
from pilot_core.tools import ToolContext


class FakeCalService:
    def find_projects(self, actor, query, limit):
        assert actor.tenant_id == "org-1"
        return [{"project_id": "7", "name": "Hammer Lane", "status": "Lead"}]

    def project_overview(self, actor, project_id):
        if project_id != "7":
            return {}
        return {
            "project_id": "7",
            "name": "Hammer Lane",
            "client": "Acme",
            "status": "Lead",
            "project_number": "BC-2026-0001",
            "city": "Tampa",
            "state": "FL",
        }


def test_read_tools_non_mutating():
    actor = Actor("u1", "User", "org-1")
    tools = {t.name: t for t in build_read_tools(FakeCalService())}
    ctx = ToolContext(actor, "sess", (), {})
    out = tools["find_projects"].execute(ctx, {"query": "Hammer"})
    assert "Hammer Lane" in out["summary"]
    overview = tools["project_overview"].execute(ctx, {"project_id": "7"})
    assert "Acme" in overview["summary"]