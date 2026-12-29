"""The project Archive folder (Joel, 21 Dec 2026): when a new version is added, the old one moves into Archive.

Worked out each time the list is read, so nothing is moved, rewritten or deleted and no database change is needed.
Three things are in Archive:

* a document archived by a person;
* earlier uploads kept under one document ("Add a new version");
* a document filed separately whose title says it is an older version of another one on the job (R5 and R8 once R9
  is filed, v1 once v2 is filed). Only estimates, proposals, drawings, schedules and internal summaries are matched
  this way: a change order, invoice, purchase order or signed document is its own record, whatever its number.
"""

from __future__ import annotations

import re

from app.models.documents import SOURCE_UPLOAD, STATUS_ARCHIVED, DocumentVersion

ARCHIVE = "Archive"

_VERSIONED_TYPES = ("ESTIMATE", "PROPOSAL", "DRAWING", "SCHEDULE", "INTERNAL_FINANCIAL_SUMMARY")
_MARKER = re.compile(r"(?<![a-z0-9])(?:version|rev|v|r)[ .]?(\d{1,3})(?![a-z0-9])", re.I)
_NOISE = re.compile(r"(?<!\d)20\d\d[ .]\d\d[ .]\d\d(?!\d)|(?<![a-z])(?:draft|final)(?![a-z])", re.I)


def version_key(title: str) -> tuple[str, int | None]:
    """(the title without its version number, date and draft/final word, the version number or None)."""
    text = re.sub(r"[_\-\u2013\u2014]+", " ", title or "")
    marker = _MARKER.search(text)
    base = _NOISE.sub(" ", _MARKER.sub(" ", text))
    base = " ".join(re.sub(r"[^a-z0-9]+", " ", base.lower()).split())
    return base, int(marker.group(1)) if marker else None


def archived_document_ids(rows) -> set:
    """Of these search rows, the ids of the documents that belong in Archive."""
    out, families = set(), {}
    for row in rows:
        d = row.document
        if getattr(d, "status", None) == STATUS_ARCHIVED:
            out.add(d.id)
            continue
        if row.source_kind != SOURCE_UPLOAD or d.document_type not in _VERSIONED_TYPES:
            continue
        base, number = version_key(d.title)
        if base:
            families.setdefault((d.document_type, d.sensitivity, base), []).append((number, d.id))
    for members in families.values():
        numbers = [n for n, _ in members if n is not None]
        if numbers:
            newest = max(numbers)
            out.update(doc_id for n, doc_id in members if (n or 0) < newest)
    return out


def earlier_versions(row) -> list:
    """The superseded uploads kept under this row's document, newest first."""
    if (getattr(row, "version_number", None) or 1) < 2:
        return []
    d = row.document
    return (DocumentVersion.query.filter_by(document_id=d.id, organization_id=d.organization_id, is_current=False)
            .order_by(DocumentVersion.version_number.desc()).all())
