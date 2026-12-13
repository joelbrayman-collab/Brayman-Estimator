"""Projects register filters for Design Standard V1 (existing Project fields only).

Figma tabs Active / Prospective / Completed / All map to operating_state and Project.status.
There is no project-manager field in the data model; the register does not offer that filter.
"""
from __future__ import annotations

from app.models.project import OPERATING_STATE_ACTIVE, OPERATING_STATE_CLOSED, Project
from app.services.project_stage import (
    STAGE_ACTIVE,
    STAGE_CONTRACTED,
    STAGE_ESTIMATING,
    STAGE_LEAD,
    STAGE_PROPOSAL_SENT,
)
from app.services.shared_api import list_closed_projects, list_current_operating_projects, list_organization_projects

PROSPECTIVE_STATUSES = frozenset({STAGE_LEAD, STAGE_ESTIMATING, STAGE_PROPOSAL_SENT})
ACTIVE_STATUSES = frozenset({STAGE_CONTRACTED, STAGE_ACTIVE})

REGISTER_TABS = ("active", "prospective", "completed", "all")
LEGACY_VIEWS = frozenset({"current", "closed"})


def normalize_register_view(view: str | None) -> str:
    if view is None or not str(view).strip():
        return "current"
    key = str(view).strip().lower()
    if key in LEGACY_VIEWS:
        return key
    if key == "completed":
        return "completed"
    return key if key in REGISTER_TABS else "current"


def _is_prospective(project: Project) -> bool:
    return (project.status or "").strip() in PROSPECTIVE_STATUSES


def _is_active_tab(project: Project) -> bool:
    status = (project.status or "").strip()
    if status in ACTIVE_STATUSES:
        return True
    if getattr(project, "operating_state", None) == OPERATING_STATE_ACTIVE and status not in PROSPECTIVE_STATUSES:
        return True
    return False


def projects_for_register_tab(organization_id: str, tab: str) -> list[Project]:
    tab = normalize_register_view(tab)
    if tab == "current":
        return list(list_current_operating_projects(organization_id))
    if tab == "closed":
        return list(list_closed_projects(organization_id))
    if tab == "completed":
        return list(list_closed_projects(organization_id))
    if tab == "all":
        return list(list_organization_projects(organization_id))
    current = list_current_operating_projects(organization_id)
    if tab == "prospective":
        return [p for p in current if _is_prospective(p)]
    return [p for p in current if _is_active_tab(p)]


def register_tab_counts(organization_id: str) -> dict[str, int]:
    current = list_current_operating_projects(organization_id)
    closed = list_closed_projects(organization_id)
    return {
        "active": sum(1 for p in current if _is_active_tab(p)),
        "prospective": sum(1 for p in current if _is_prospective(p)),
        "completed": len(closed),
        "all": len(current) + len(closed),
    }


def filter_by_stage(projects: list[Project], stage: str | None) -> list[Project]:
    want = (stage or "").strip()
    if not want or want.lower() == "all":
        return projects
    return [p for p in projects if (p.status or "").strip() == want]


def sort_projects(projects: list[Project], key: str | None, direction: str | None) -> list[Project]:
    sort_key = (key or "name").strip().lower()
    desc = (direction or "asc").strip().lower() == "desc"
    rows = list(projects)

    def ref(p: Project):
        return (p.project_number or "", p.name or "", p.id)

    if sort_key == "reference":
        rows.sort(key=lambda p: ref(p), reverse=desc)
    elif sort_key == "customer":
        rows.sort(key=lambda p: (p.client.name if p.client else "", p.name or ""), reverse=desc)
    elif sort_key == "status":
        rows.sort(key=lambda p: (p.status or "", p.name or ""), reverse=desc)
    else:
        rows.sort(key=lambda p: (p.name or "", p.project_number or ""), reverse=desc)
    return rows