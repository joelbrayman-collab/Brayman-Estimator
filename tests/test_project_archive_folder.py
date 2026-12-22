"""The project Archive folder: a newer version moves the older one into Archive (Joel, 21 Dec 2026)."""

import io
import zipfile

import pytest

from app.services.documents import archive_folder as A
from app.services.documents import filing, ingest
from app.services.documents.ingest import Actor
from tests.documents_support import STAFF, app, file_pdf, make_world, signed_in, text_pdf  # noqa: F401


def test_version_key():
    r8 = A.version_key("Bart-Geleynse Geleynse-Project-Estimate Option-2-Metal-Roof R8 2026-11-24")
    r9 = A.version_key("Bart-Geleynse_Geleynse-Project-Estimate_Option-2-Metal-Roof_R9-DRAFT_2026-12-21")
    assert r8[0] == r9[0] and (r8[1], r9[1]) == (8, 9)
    assert A.version_key("Estimate v2")[1] == 2 and A.version_key("Summary REV3")[1] == 3
    assert A.version_key("Option 2 Metal Roof estimate")[1] is None, "an option number is not a version"
    assert A.version_key("Option 1 Estimate R8")[0] != A.version_key("Option 2 Estimate R8")[0]


def _groups(page):
    """(heading, the html of that group) from the project page."""
    return {chunk.split('"', 1)[0]: chunk for chunk in page.split('data-document-group="')[1:]}


@pytest.mark.no_office_auth
def test_archive_is_on_every_project_even_when_empty(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    page = staff.get(f"/projects/{world['project'].id}").get_data(as_text=True)
    assert "data-archive-empty" in _groups(page)["Archive"]
    assert "No completed documents on this job yet" in page


@pytest.mark.no_office_auth
def test_older_versions_move_to_archive(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    file_pdf(world["owner"], "PROJECT", pid, "a.pdf", "old", type_code="ESTIMATE", title="Deck Estimate R8")
    newer = file_pdf(world["owner"], "PROJECT", pid, "b.pdf", "new", type_code="ESTIMATE", title="Deck Estimate R9")
    file_pdf(world["owner"], "PROJECT", pid, "c.pdf", "co one", type_code="CHANGE_ORDER", title="Change order v1")
    file_pdf(world["owner"], "PROJECT", pid, "d.pdf", "co two", type_code="CHANGE_ORDER", title="Change order v2")
    ingest.add_version(newer, Actor.of(world["owner"]), ingest.prepare_upload("b2.pdf", text_pdf("newer still")))

    groups = _groups(staff.get(f"/projects/{pid}").get_data(as_text=True))
    assert "Deck Estimate R8" in groups["Archive"] and "Deck Estimate R8" not in groups["Estimates and Proposals"]
    assert "Deck Estimate R9" in groups["Estimates and Proposals"]
    assert "Deck Estimate R9 (version 1)" in groups["Archive"]
    assert "Change order v1" in groups["Change Orders"], "change orders are separate records, never archived"

    tree = {n["name"]: n["children"] for n in staff.get(f"/projects/{pid}/documents/tree.json").get_json()}
    assert sorted(n["title"] for n in tree[filing.ARCHIVE]) == ["Deck Estimate R8", "Deck Estimate R9"]
    assert [n["title"] for n in tree[filing.CUSTOMER] if "Estimate" in n["title"]] == ["Deck Estimate R9"]
    old_link = [n for n in tree[filing.ARCHIVE] if n["name"].startswith("v1 - ")][0]["download"]
    assert staff.get(old_link).status_code == 200

    names = zipfile.ZipFile(io.BytesIO(staff.get(f"/projects/{pid}/documents/folder.zip").data)).namelist()
    assert any(n.endswith("/Archive/a.pdf") for n in names) and any(n.endswith("/Archive/v1 - b.pdf") for n in names)
    assert any(n.endswith("/CUSTOMER-FACING/b2.pdf") for n in names)
