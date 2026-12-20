"""Complete list of a project's documents for the Project page chart (Joel, 20 Dec 2026).

Every active document filed on the job, from the Documents feature's own search, so access and sensitivity rules are
exactly Documents'. Signed copies, estimates, plans, uploads and generated contracts all appear. Read only."""

from __future__ import annotations

from flask import url_for

from app.models.documents import CONTEXT_PROJECT
from app.services.documents.search import Filters, search
from app.services.documents.sources import SOURCE_LABELS, connect_project_lazily
from app.services.documents.types import type_label


def project_documents_list(scope, organization_id: str, project_id: int) -> list[dict]:
    connect_project_lazily(organization_id, project_id)  # existing plans, contracts and signed PDFs are filed first
    page = search(scope, Filters(context_kind=CONTEXT_PROJECT, context_id=project_id), page=1, page_size=500)
    rows = []
    for row in page.rows:
        d = row.document
        rows.append({
            "title": d.title,
            "type": type_label(d.document_type),
            "reference": d.reference_number or "",
            "source": SOURCE_LABELS.get(row.source_kind, "Filed document"),
            "added": d.created_at,
            "added_by": d.created_by_name or "",
            "open": url_for("documents.detail", public_id=d.public_id),
            "download": url_for("documents.file", public_id=d.public_id, download=1),
        })
    rows.sort(key=lambda r: r["added"] or 0, reverse=True)
    return rows
