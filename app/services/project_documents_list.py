"""Project Documents chart for the Project page (Joel, 20 Dec 2026): only finished documents, under category headings.

Anything not finished belongs in Outstanding Actions (unsigned change orders, proposals awaiting an answer, contracts
not yet signed, supplier quotes awaited), so a document is listed here only once it is complete: a contract the system
generated but nobody has signed is left out, while the CaliSIGN signed copy, uploaded files and plans are in.
Documents' own search supplies the rows, so access and sensitivity rules are exactly Documents'. Read only."""

from __future__ import annotations

from flask import url_for

from app.models.documents import CONTEXT_PROJECT
from app.services.documents.search import Filters, search
from app.models.documents import SOURCE_GENERATED_CONTRACT, SOURCE_SIGNING_EXECUTED
from app.services.documents.sources import SOURCE_LABELS, connect_project_lazily
from app.services.documents.filing import subfolder_for
from app.services.documents.types import type_label


HEADINGS = (
    ("Estimates and Proposals", ("ESTIMATE", "PROPOSAL")),
    ("Contracts and Approvals", ("CONTRACT", "SIGNED_CONTRACT", "APPROVAL")),
    ("Change Orders", ("CHANGE_ORDER",)),
    ("Supplier Quotes and Orders", ("SUPPLIER_QUOTE", "PURCHASE_ORDER", "SUBCONTRACT", "PRODUCT_INFO")),
    ("Drawings and Specifications", ("DRAWING", "SPECIFICATION", "INSTRUCTION")),
    ("Permits and Insurance", ("PERMIT", "INSURANCE_CERT", "SAFETY")),
    ("Invoices", ("INVOICE",)),
    ("Schedule", ("SCHEDULE",)),
    ("Photos", ("PHOTO",)),
    ("Closeout and Warranty", ("CLOSEOUT", "WARRANTY")),
)
INTERNAL_HEADING = "Internal (do not share)"
OTHER_HEADING = "Other Documents"


def heading_for(document) -> str:
    if subfolder_for(document.document_type, document.sensitivity, document.title).upper().startswith("INTERNAL"):
        return INTERNAL_HEADING
    for name, codes in HEADINGS:
        if document.document_type in codes:
            return name
    return OTHER_HEADING


def project_documents_list(scope, organization_id: str, project_id: int) -> list[dict]:
    """Groups in a fixed order, empty ones left out: [{"heading", "rows": [...]}]."""
    connect_project_lazily(organization_id, project_id)  # existing plans, contracts and signed PDFs are filed first
    page = search(scope, Filters(context_kind=CONTEXT_PROJECT, context_id=project_id), page=1, page_size=500)
    groups: dict[str, list] = {}
    for row in page.rows:
        d = row.document
        if row.source_kind == SOURCE_GENERATED_CONTRACT:
            continue  # generated, not signed: still in progress
        groups.setdefault(heading_for(d), []).append({
            "title": d.title,
            "type": type_label(d.document_type),
            "reference": d.reference_number or "",
            "source": SOURCE_LABELS.get(row.source_kind, "Filed document"),
            # Joel, 21 Dec 2026: a PDF we were sent is "Received", never "Complete". Only a CaliSIGN signed copy is a
            # finished process: light blue Executed.
            "status": "Executed" if row.source_kind == SOURCE_SIGNING_EXECUTED else "Received",
            "status_class": ("status-sign-executed" if row.source_kind == SOURCE_SIGNING_EXECUTED
                             else "status-sign-unsigned"),
            "added": d.created_at,
            "added_by": d.created_by_name or "",
            "open": url_for("documents.detail", public_id=d.public_id),
            "download": url_for("documents.file", public_id=d.public_id, download=1),
        })
    order = [h for h, _ in HEADINGS] + [OTHER_HEADING, INTERNAL_HEADING]
    out = []
    for heading in order:
        rows = groups.get(heading)
        if rows:
            rows.sort(key=lambda r: r["added"] or 0, reverse=True)
            out.append({"heading": heading, "rows": rows})
    return out
