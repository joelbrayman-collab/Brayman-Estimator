"""Project Documents chart for the Project page (Joel, 20 Dec 2026): only finished documents, under category headings.

Anything not finished belongs in Outstanding Actions (unsigned change orders, proposals awaiting an answer, contracts
not yet signed, supplier quotes awaited), so a document is listed here only once it is complete: a contract the system
generated but nobody has signed is left out, while the CaliSIGN signed copy, uploaded files and plans are in.
Older versions are under Archive (documents/archive_folder.py).
Documents' own search supplies the rows, so access and sensitivity rules are exactly Documents'. Read only."""

from __future__ import annotations

from flask import url_for

from app.models.documents import CONTEXT_PROJECT
from app.services.documents.archive_folder import ARCHIVE, archived_document_ids, earlier_versions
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


def _entry(row, *, version=None, internal=False) -> dict:
    d = row.document
    extra = {"v": version.version_number} if version is not None else {}
    executed = row.source_kind == SOURCE_SIGNING_EXECUTED
    return {
        "title": f"{d.title} (version {version.version_number})" if version is not None else d.title,
        "type": type_label(d.document_type) + (" (internal, do not share)" if internal else ""),
        "reference": d.reference_number or "",
        "source": SOURCE_LABELS.get(row.source_kind, "Filed document"),
        # Joel, 21 Dec 2026: a PDF we were sent is "Received", never "Complete". Only a CaliSIGN signed copy is a
        # finished process: light blue Executed.
        "status": "Executed" if executed else "Received",
        "status_class": "status-sign-executed" if executed else "status-sign-unsigned",
        "added": (version or d).created_at,
        "added_by": (version or d).created_by_name or "",
        "open": (url_for("documents.file", public_id=d.public_id, **extra) if version is not None
                 else url_for("documents.detail", public_id=d.public_id)),
        "download": url_for("documents.file", public_id=d.public_id, download=1, **extra),
    }


def project_documents_list(scope, organization_id: str, project_id: int) -> list[dict]:
    """Groups in a fixed order, empty ones left out: [{"heading", "rows": [...]}]. Archive is always last, and is
    there on every project even while it is empty."""
    connect_project_lazily(organization_id, project_id)  # existing plans, contracts and signed PDFs are filed first
    page = search(scope, Filters(context_kind=CONTEXT_PROJECT, context_id=project_id, status="ALL"), page=1,
                  page_size=500)
    rows = [r for r in page.rows if r.source_kind != SOURCE_GENERATED_CONTRACT]  # generated, not signed
    old = archived_document_ids(rows)
    groups: dict[str, list] = {}
    archive: list = []
    for row in rows:
        d = row.document
        heading = heading_for(d)
        internal = heading == INTERNAL_HEADING
        if getattr(d, "id", None) in old:
            archive.append(_entry(row, internal=internal))
        else:
            groups.setdefault(heading, []).append(_entry(row))
        archive.extend(_entry(row, version=v, internal=internal) for v in earlier_versions(row))
    order = [h for h, _ in HEADINGS] + [OTHER_HEADING, INTERNAL_HEADING]
    out = []
    for heading in order:
        entries = groups.get(heading)
        if entries:
            entries.sort(key=lambda r: r["added"] or 0, reverse=True)
            out.append({"heading": heading, "rows": entries})
    archive.sort(key=lambda r: r["added"] or 0, reverse=True)
    out.append({"heading": ARCHIVE, "rows": archive})
    return out
