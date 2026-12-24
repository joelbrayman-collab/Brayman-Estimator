"""What a person reads for a saved copy of the internal summary (Joel, 24 Dec 2026).

Never the internal "REV2": it names the document and whose it is, e.g.
"Bart Geleynse customer estimate, saved copy 2". ``label`` (REVn) stays for file names, data attributes and
the frozen PDFs, whose content must not change (approvals compare fingerprints).

Defined here, not in the model file, because it is presentation only: no column, table or schema change.
Importing this module attaches ``InternalSummaryRevision.display_name``.
"""
from __future__ import annotations

from app import db
from app.models.internal_summary import DOCUMENT_TYPE_CUSTOMER_ESTIMATE, InternalSummaryRevision


def _display_name(self) -> str:
    who = ""
    try:
        from app.models import Project

        project = db.session.get(Project, self.project_id)
        client = getattr(project, "client", None)
        who = (getattr(client, "name", "") or getattr(project, "name", "") or "").strip()
    except Exception:  # a label must never break a page
        pass
    kind = ("customer estimate" if self.document_type == DOCUMENT_TYPE_CUSTOMER_ESTIMATE
            else "internal project financial summary")
    text = f"{who} {kind}".strip() if who else kind.capitalize()
    return f"{text}, saved copy {self.revision_number}"


InternalSummaryRevision.display_name = property(_display_name)
