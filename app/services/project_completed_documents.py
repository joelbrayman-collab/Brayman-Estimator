"""Completed documents for one project (Joel, 20 Dec 2026): every signed-and-finished document, newest first.

A document is complete when its signing request is EXECUTED, or SIGNED where no countersignature is required.
Read only. Rows carry a link to the record and, when an executed copy is kept, to its download."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from flask import url_for

from app.models.signing import (
    DOCUMENT_FAMILY_CHANGE_ORDER,
    DOCUMENT_FAMILY_CONTRACT,
    STATUS_EXECUTED,
    STATUS_SIGNED,
    SigningRequest,
)

_NAMES = {
    "CHANGE_ORDER": "Change order",
    "CONTRACT": "Contract",
    "SUPPLIER_ORDER": "Purchase order",
    "SUPPLIER_DELIVERY_CHANGE": "Delivery change",
    "SUBCONTRACT": "Subcontract",
    "INTERNAL_APPROVAL": "Internal approval",
    "QUOTATION": "Quotation",
}


def _record_link(req: SigningRequest) -> Optional[str]:
    try:
        if req.document_family == DOCUMENT_FAMILY_CHANGE_ORDER:
            return url_for("project_controls.view_change_order", id=req.source_record_id)
        if req.document_family == DOCUMENT_FAMILY_CONTRACT:
            return url_for("projects.review_contract", id=req.project_id)
        if req.document_family == "QUOTATION":
            return url_for("proposals.view_proposal", id=req.source_record_id)
    except Exception:
        return None
    return None


def _title(req: SigningRequest) -> str:
    if req.document_family == DOCUMENT_FAMILY_CHANGE_ORDER:
        try:
            from app.project_controls.models import ChangeOrder

            co = ChangeOrder.query.get(req.source_record_id)
            if co is not None:
                return f"{co.number}: {co.title}" if co.title else str(co.number)
        except Exception:
            pass
    return req.request_number


def _signer(req: SigningRequest) -> str:
    for p in req.participants or []:
        if p.signed_at is not None and p.user_id is None and (p.confirmed_signer_name or p.invited_name):
            return p.confirmed_signer_name or p.invited_name
    return ""


def completed_documents(organization_id: str, project_id: int) -> list[dict]:
    rows = SigningRequest.query.filter(
        SigningRequest.organization_id == organization_id,
        SigningRequest.project_id == project_id,
        SigningRequest.status.in_((STATUS_EXECUTED, STATUS_SIGNED)),
    ).all()
    out = []
    for req in rows:
        executed = req.status == STATUS_EXECUTED
        if not executed and req.countersign_required:
            continue  # signed by the customer but still waiting for Brayman: not complete yet
        done = req.executed_at or req.countersigned_at
        if done is None:
            done = next((p.signed_at for p in (req.participants or []) if p.signed_at), None)
        out.append({
            "document": _NAMES.get(req.document_family, "Document"),
            "title": _title(req),
            "reference": req.request_number,
            "signed_by": _signer(req),
            "completed": done,
            "href": _record_link(req),
            "download": url_for("signing_office.download_executed", request_id=req.id) if executed else None,
        })
    out.sort(key=lambda r: (r["completed"] is not None, r["completed"] or datetime.min), reverse=True)
    return out
