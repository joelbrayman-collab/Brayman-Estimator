"""Why a contract cannot be made yet, in plain words, with the exact fact that is missing and, only where the person is allowed
to act on it, the screen that fixes it. Read only: it never invents a default, never fills a fact in and never bypasses the
generation rules. It mirrors the checks in contract_generation, so after the fix the same Generate button is the retry."""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from flask import url_for


def _gap(code: str, text: str, *, fix_url: Optional[str] = None, fix_label: Optional[str] = None, who: str = "office") -> dict:
    return {"code": code, "text": text, "fix_url": fix_url, "fix_label": fix_label, "who": who}


def commercial_gaps(project, version, proposal=None) -> list:
    """The specific commercial facts the contract needs that this job does not have yet."""
    from app.services.contract_generation import _location_address

    out = []
    client = getattr(project, "client", None)
    if client is None or not (client.name or "").strip():
        out.append(_gap("CUSTOMER", "The job has no customer.", fix_label="Choose the customer",
                        fix_url=url_for("projects.correct_project_client_page", id=project.id)))
    if not (project.name or "").strip():
        out.append(_gap("PROJECT_NAME", "The job has no name.", fix_url=url_for("projects.view_project", id=project.id),
                        fix_label="Open the project"))
    if not ((project.address or "").strip() or _location_address(project)):
        out.append(_gap("ADDRESS", "The job has no street address and municipality.", fix_label="Add the job address",
                        fix_url=url_for("projects.edit_project_location", id=project.id)))
    estimate = getattr(version, "estimate", None)
    if estimate is None or not (estimate.estimate_number or "").strip():
        out.append(_gap("ESTIMATE_NUMBER", "The estimate has no number.", who="office"))
    if version is None or (Decimal(version.total or 0) <= 0 and Decimal(version.subtotal or 0) <= 0):
        out.append(_gap("AMOUNT", "The estimate has no price, so the contract has no amount.",
                        fix_label="Open the estimate",
                        fix_url=(url_for("estimates.view_version", id=estimate.id, version_id=version.id)
                                 if estimate is not None and version is not None else None)))
    return out


_PLATFORM = {
    "MISSING_PRESENTATION_MASTER": "The company's approved contract template is not loaded yet.",
    "NO_ACTIVE_PACKAGE": "There is no approved contract wording (legal content package) for this job's jurisdiction yet.",
    "PACKAGE_NOT_ACTIVE": "The contract wording for this jurisdiction is not active yet.",
    "JURISDICTION_NOT_SUPPORTED": "Contract wording is not available for this job's jurisdiction yet.",
    "MISSING_REQUIRED_LEGAL_OBJECT": "The approved contract wording is missing a required clause.",
    "LEGAL_OBJECT_NOT_AUTHORITATIVE": "A required clause of the contract wording is not approved yet.",
}


def setup_gap(code: str, organization_id: str, user) -> Optional[dict]:
    """A block that is not about this job's facts: contract wording or the template. Only the platform owner can set it up,
    so the setup link is offered only to that person; everyone else is told who to ask. Nothing here is a bypass."""
    text = _PLATFORM.get(code)
    if text is None:
        return None
    from app.services import company_provisioning as cp

    link = None
    try:
        if user is not None and cp.can_provision(user):
            link = url_for("platform_companies.setup", org_id=organization_id)
    except Exception:  # noqa: BLE001 - a setup link is a convenience, never a reason to fail the page
        link = None
    return _gap(code, text + (" " if link else " Ask the platform owner to set it up for this company; it cannot be skipped. "),
                fix_url=link, fix_label="Open this company's setup" if link else None, who="platform owner")


def contract_gaps(project, version, proposal, *, organization_id: str, user=None, block_code: Optional[str] = None) -> list:
    """Everything known to stand in the way, most actionable first. Empty when nothing is known to be missing."""
    gaps = commercial_gaps(project, version, proposal)
    if gaps:
        return gaps
    code = block_code
    if not code:
        from app.services.legal_content import select_legal_content_package_for_project

        selection = select_legal_content_package_for_project(project.id)
        if not (selection.available):
            code = selection.block_code or "NO_ACTIVE_PACKAGE"
    extra = setup_gap(code, organization_id, user) if code else None
    return [extra] if extra else []
