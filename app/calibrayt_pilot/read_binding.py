"""Bind CalReadService to org-scoped SQLAlchemy accessors."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from flask_login import current_user
from pilot_core import Actor

from app.calibrayt_pilot.read_tools import CalReadService
from app.models.project import Project, ProjectLocation
from app.services.shared_api import customer_projects_only


class AppCalReadService(CalReadService):
    def _org_id(self, actor: Actor) -> str:
        tid = str(actor.tenant_id or "").strip()
        if tid and tid != "default":
            return tid
        return str(getattr(current_user, "organization_id", "") or "")

    def _base(self, actor: Actor):
        org = self._org_id(actor)
        return customer_projects_only(Project.query.filter_by(organization_id=org))

    def find_projects(self, actor: Actor, query: str, limit: int) -> Sequence[Mapping[str, Any]]:
        q = self._base(actor)
        text = (query or "").strip()
        if text:
            like = f"%{text}%"
            q = q.filter((Project.name.ilike(like)) | (Project.project_number.ilike(like)))
        rows: list[dict[str, Any]] = []
        for p in q.order_by(Project.name.asc()).limit(limit):
            rows.append(self._row(p))
        return rows

    def project_overview(self, actor: Actor, project_id: str) -> Mapping[str, Any]:
        try:
            pid = int(project_id)
        except (TypeError, ValueError):
            return {}
        p = self._base(actor).filter(Project.id == pid).first()
        return self._row(p) if p else {}

    @staticmethod
    def _row(p: Project | None) -> dict[str, Any]:
        if p is None:
            return {}
        client_name = ""
        client_rel = getattr(p, "client", None)
        if client_rel is not None:
            client_name = str(getattr(client_rel, "name", "") or "")
        city, state = "", ""
        loc = ProjectLocation.query.filter_by(project_id=p.id).first()
        if loc is not None:
            city = str(getattr(loc, "city", "") or "")
            state = str(getattr(loc, "state", "") or "")
        return {
            "project_id": str(p.id),
            "name": str(p.name or ""),
            "client": client_name,
            "status": str(getattr(p, "status", "") or ""),
            "project_number": str(getattr(p, "project_number", "") or ""),
            "city": city,
            "state": state,
        }