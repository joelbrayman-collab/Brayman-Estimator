"""PRE-M3-1: what a signing request is ABOUT, as one value: exactly one project, service order or Quick Quote, in one company.

This needs no schema change. Today every request has a project (the project case behaves exactly as before); the M3 revision
(migrations/pre_m3/, isolated, rehearsed on a disposable database, not in the migration chain) adds the other two sources.
The company is always taken from the parent record, never inferred from the first organisation, and a family is only allowed
a source kind that suits it. Estimate.project_id stays mandatory: a Quick Quote is signed before any estimate exists."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app import db

KIND_PROJECT, KIND_SERVICE_ORDER, KIND_QUICK_QUOTE = "PROJECT", "SERVICE_ORDER", "QUICK_QUOTE"
KINDS = (KIND_PROJECT, KIND_SERVICE_ORDER, KIND_QUICK_QUOTE)
# Which families may be signed on which source. Every existing family stays project-sourced; only these open the others.
FAMILY_SOURCES = {
    "QUOTATION": (KIND_PROJECT, KIND_SERVICE_ORDER, KIND_QUICK_QUOTE),
    "CHANGE_ORDER": (KIND_PROJECT, KIND_SERVICE_ORDER),
}
PROJECT_ONLY = (KIND_PROJECT,)


class SigningSourceError(ValueError):
    """The signing source is missing, ambiguous, in another company, or not allowed for this document."""


@dataclass(frozen=True)
class SigningSource:
    kind: str
    id: int
    organization_id: str

    def __post_init__(self):
        if self.kind not in KINDS:
            raise SigningSourceError("Choose exactly one of a project, a service call or a quick quote.")

    def allowed_for(self, document_family: str) -> bool:
        return self.kind in FAMILY_SOURCES.get(document_family, PROJECT_ONLY)

    def require_family(self, document_family: str) -> "SigningSource":
        if not self.allowed_for(document_family):
            raise SigningSourceError(f"A {document_family.lower().replace('_', ' ')} cannot be signed on a "
                                     f"{self.kind.lower().replace('_', ' ')}.")
        return self

    def columns(self) -> dict:
        """The three nullable source columns, exactly one set (what the M3 three-way check enforces in the database)."""
        return {"project_id": self.id if self.kind == KIND_PROJECT else None,
                "service_work_order_id": self.id if self.kind == KIND_SERVICE_ORDER else None,
                "quick_quote_id": self.id if self.kind == KIND_QUICK_QUOTE else None}


def one_source(*, organization_id: str, project_id=None, service_work_order_id=None, quick_quote_id=None) -> SigningSource:
    """Exactly one source, verified in the company through its parent record."""
    given = [(k, v) for k, v in ((KIND_PROJECT, project_id), (KIND_SERVICE_ORDER, service_work_order_id),
                                 (KIND_QUICK_QUOTE, quick_quote_id)) if v is not None]
    if len(given) != 1:
        raise SigningSourceError("Choose exactly one of a project, a service call or a quick quote.")
    kind, ident = given[0]
    parent = _parent(kind, ident)
    if parent is None or parent.organization_id != organization_id:
        raise SigningSourceError("That record was not found in this company.")
    return SigningSource(kind=kind, id=int(ident), organization_id=parent.organization_id)


def _parent(kind, ident):
    if kind == KIND_PROJECT:
        from app.models.project import Project
        return db.session.get(Project, int(ident))
    if kind == KIND_SERVICE_ORDER:
        from app.models.service_work_order import ServiceWorkOrder
        return db.session.get(ServiceWorkOrder, int(ident))
    from app.models.quick_quote import QuickQuote
    return db.session.get(QuickQuote, int(ident))


def from_request(request) -> SigningSource:
    """The source of an existing request. Today always the project; after M3 whichever of the three columns is set."""
    return one_source(organization_id=request.organization_id, project_id=getattr(request, "project_id", None),
                      service_work_order_id=getattr(request, "service_work_order_id", None),
                      quick_quote_id=getattr(request, "quick_quote_id", None))


def project_of(request):
    """The project a request is about, or None when it is about a service call or Quick Quote. Readers use this instead of
    assuming ``request.project_id`` is set."""
    from app.models.project import Project

    pid: Optional[int] = getattr(request, "project_id", None)
    return db.session.get(Project, pid) if pid else None
