"""Finder-style tree of a project's documents (Joel, 9 Dec 2026). Read-only; documents come from the existing
search, so access and sensitivity rules are exactly the Documents feature's own."""

from __future__ import annotations

from flask import url_for

from app.models.documents import CONTEXT_PROJECT
from app.services.documents import filing
from app.services.documents.archive_folder import archived_document_ids, earlier_versions
from app.services.documents.search import Filters, search
from app.services.documents.types import type_label


def _file_node(row):
    d = row.document
    return {"kind": "file", "name": row.filename or d.title, "title": d.title, "type": type_label(d.document_type),
            "size": row.byte_size, "version": row.version_number,
            "added": d.created_at.strftime("%b %d, %Y") if d.created_at else "",
            "open": url_for("documents.detail", public_id=d.public_id),
            "download": url_for("documents.file", public_id=d.public_id, download=1)}


def _version_node(row, version):
    d = row.document
    args = {"public_id": d.public_id, "v": version.version_number}
    return {**_file_node(row), "name": f"v{version.version_number} - {version.original_filename}",
            "size": version.byte_size, "version": version.version_number,
            "added": version.created_at.strftime("%b %d, %Y") if version.created_at else "",
            "open": url_for("documents.file", **args), "download": url_for("documents.file", download=1, **args)}


def _by_name(nodes):
    return sorted(nodes, key=lambda f: f["name"].lower())


def project_subfolders(scope, project):
    """The standard subfolders (all of them, empty ones too) with their documents. Older versions sit in Archive,
    the internal ones in their own do-not-share folder inside it."""
    page = search(scope, Filters(context_kind=CONTEXT_PROJECT, context_id=project.id, status="ALL"), page=1,
                  page_size=500)
    old = archived_document_ids(page.rows)
    buckets = {name: [] for name in filing.SUBFOLDERS}
    archived_internal = []
    for row in page.rows:
        d = row.document
        folder = filing.subfolder_for(d.document_type, d.sensitivity, d.title)
        archive = archived_internal if folder == filing.INTERNAL else buckets[filing.ARCHIVE]
        (archive if d.id in old else buckets[folder]).append(_file_node(row))
        archive.extend(_version_node(row, v) for v in earlier_versions(row))
    folders = [{"kind": "folder", "name": name, "children": _by_name(files)} for name, files in buckets.items()]
    if archived_internal:
        folders[-1]["children"].append(
            {"kind": "folder", "name": filing.INTERNAL, "children": _by_name(archived_internal)})
    return folders


def project_tree(scope, project):
    return {"kind": "folder", "name": filing.project_folder(project), "children": project_subfolders(scope, project)}


def company_tree(scope, projects):
    """A. PROJECTS / year / stage / project. Project folders load their subfolders when opened."""
    years = {}
    for p in projects:
        stage = years.setdefault(filing.project_year(p), {}).setdefault(filing.stage_for(p), [])
        stage.append({"kind": "folder", "name": filing.project_folder(p), "lazy": url_for(
            "documents.project_tree_json", project_id=p.id), "page": url_for("documents.project_documents",
                                                                              project_id=p.id)})
    out = []
    for year in sorted(years, reverse=True):
        stages = [{"kind": "folder", "name": s, "children": sorted(years[year].get(s, []), key=lambda n: n["name"])}
                  for s in filing.STAGES]
        out.append({"kind": "folder", "name": year, "children": stages})
    return {"kind": "folder", "name": filing.ROOT, "children": out}
