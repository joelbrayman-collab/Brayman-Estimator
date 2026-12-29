"""One disciplined folder structure for every project's documents (Joel, 9 Dec 2026).

Pure functions, no database writes. The same path is used by the Finder-style pages and by the zip download, and is
what a Mac-side sync helper will file into the Sync folder, so every project looks the same:

    A. PROJECTS / <year> / <stage> / <BC number - project name> / <subfolder> / <file>

Stage follows the project (Estimates, Booked, Completed, Lost). The subfolder follows the document type; anything
the Documents feature marks as economics or financial goes to "INTERNAL - DO NOT SHARE".
"""

from __future__ import annotations

import re

ROOT = "A. PROJECTS"
INTERNAL = "INTERNAL - DO NOT SHARE"
CUSTOMER = "CUSTOMER-FACING"
QUOTES = "Source Quotes & Purchases"
DRAWINGS = "Drawings & Specs"
PHOTOS = "Photos"
PERMITS = "Permits & Compliance"
CLOSEOUT = "Closeout & Warranty"
SCHEDULE = "Schedule"
OTHER = "Other"
ARCHIVE = "Archive"  # older versions (documents/archive_folder.py)

# The standard subfolders, in the order every project shows them (empty ones still appear).
SUBFOLDERS = (CUSTOMER, INTERNAL, QUOTES, DRAWINGS, PERMITS, SCHEDULE, PHOTOS, CLOSEOUT, OTHER, ARCHIVE)

_BY_TYPE = {
    "PROPOSAL": CUSTOMER, "CONTRACT": CUSTOMER, "SIGNED_CONTRACT": CUSTOMER, "CHANGE_ORDER": CUSTOMER,
    "APPROVAL": CUSTOMER, "ESTIMATE": CUSTOMER, "INVOICE": CUSTOMER,
    "INTERNAL_FINANCIAL_SUMMARY": INTERNAL,
    "SUPPLIER_QUOTE": QUOTES, "PURCHASE_ORDER": QUOTES, "SUBCONTRACT": QUOTES, "PRODUCT_INFO": QUOTES,
    "DRAWING": DRAWINGS, "SPECIFICATION": DRAWINGS, "INSTRUCTION": DRAWINGS,
    "PERMIT": PERMITS, "INSURANCE_CERT": PERMITS, "SAFETY": PERMITS,
    "SCHEDULE": SCHEDULE, "PHOTO": PHOTOS, "CLOSEOUT": CLOSEOUT, "WARRANTY": CLOSEOUT,
}

STAGES = ("1 - Estimates", "2 - Booked", "3 - Completed", "4 - Lost")


def subfolder_for(document_type, sensitivity="STANDARD", title=""):
    """The project subfolder for a document. Economics and financial sensitivity, or 'internal' in the title,
    always files under INTERNAL - DO NOT SHARE (an internal cost breakdown is never customer-facing)."""
    if (sensitivity or "").upper() in ("ECONOMICS", "FINANCIAL") and document_type != "INVOICE":
        return INTERNAL
    if re.search(r"(?<![a-z])internal(?![a-z])", title or "", re.I):
        return INTERNAL
    return _BY_TYPE.get(document_type, OTHER)


def stage_for(project):
    status = (getattr(project, "status", "") or "").lower()
    if (getattr(project, "operating_state", "") or "") == "CLOSED" or status in ("completed", "complete", "closed"):
        return STAGES[2]
    if any(w in status for w in ("lost", "declin", "cancel", "reject")):
        return STAGES[3]
    if status in ("", "lead", "estimating", "estimate", "proposed", "quoted", "proposal"):
        return STAGES[0]
    return STAGES[1]


def _clean(name):
    return re.sub(r"[\\/:*?\"<>|]+", "", name or "").strip(" .") or "Untitled"


def project_folder(project):
    number = getattr(project, "project_number", "") or ""
    name = _clean(getattr(project, "name", ""))
    return f"{number} - {name}" if number else name


def project_year(project):
    number = getattr(project, "project_number", "") or ""
    match = re.search(r"(20\d\d)", number)
    if match:
        return match.group(1)
    created = getattr(project, "created_at", None)
    return str(created.year) if created else "Undated"


def project_root(project):
    """Path parts down to the project folder."""
    return [ROOT, project_year(project), stage_for(project), project_folder(project)]


def document_path(project, document_type, sensitivity, title, filename):
    parts = project_root(project) + [subfolder_for(document_type, sensitivity, title), _clean(filename)]
    return "/".join(parts)
