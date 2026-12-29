"""The project Archive folder: a newer version moves the older one into Archive (Joel, 21 Dec 2026)."""

import io
import zipfile

import pytest

from app.services.documents import archive_folder as A
from app.services.documents import filing, ingest
from app.services.documents.ingest import Actor
from tests.documents_support import STAFF, app, file_pdf, make_world, signed_in, text_pdf  # noqa: F401


def test_version_key():
    r8 = A.version_key("Sam-Example Example-Project-Estimate Option-2-Metal-Roof R8 2026-11-24")
    r9 = A.version_key("Sam-Example_Example-Project-Estimate_Option-2-Metal-Roof_R9-DRAFT_2026-12-21")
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
    assert "No documents on this job yet" in page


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


# ---------------------------------------------------------------------------------------- wt3-archive78 additions
def _tree(client, pid):
    return {n["name"]: n["children"] for n in client.get(f"/projects/{pid}/documents/tree.json").get_json()}


def _zip(client, pid):
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/projects/{pid}/documents/folder.zip").data))
    return {n: z.read(n) for n in z.namelist() if not n.endswith("/")}


@pytest.mark.no_office_auth
def test_only_older_estimate_revisions_are_archived_everything_else_stays_distinct(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    own = world["owner"]
    for name, code, title in (
            ("e1.pdf", "ESTIMATE", "Deck Estimate Option 1 R8"), ("e2.pdf", "ESTIMATE", "Deck Estimate Option 2 R8"),
            ("e3.pdf", "ESTIMATE", "Deck Estimate Option 2 R9"), ("e4.pdf", "ESTIMATE", "Railing Estimate"),
            ("co1.pdf", "CHANGE_ORDER", "Change order v1"), ("co2.pdf", "CHANGE_ORDER", "Change order v2"),
            ("po1.pdf", "PURCHASE_ORDER", "Lumber purchase order v1"),
            ("po2.pdf", "PURCHASE_ORDER", "Lumber purchase order v2"),
            ("i1.pdf", "INVOICE", "Deck invoice R1"), ("i2.pdf", "INVOICE", "Deck invoice R2"),
            ("s1.pdf", "SIGNED_CONTRACT", "Deck contract v1"), ("s2.pdf", "SIGNED_CONTRACT", "Deck contract v2")):
        file_pdf(own, "PROJECT", pid, name, name, type_code=code, title=title)
    page = staff.get(f"/projects/{pid}").get_data(as_text=True)
    archive = _groups(page)["Archive"]
    assert "Deck Estimate Option 2 R8" in archive
    for kept in ("Deck Estimate Option 1 R8", "Deck Estimate Option 2 R9", "Railing Estimate", "Change order v1",
                 "Change order v2", "Lumber purchase order v1", "Lumber purchase order v2", "Deck invoice R1",
                 "Deck invoice R2", "Deck contract v1", "Deck contract v2"):
        assert kept not in archive, kept
        assert kept in page, kept
    archived_titles = {n["title"] for n in _tree(staff, pid)[filing.ARCHIVE]}
    assert archived_titles == {"Deck Estimate Option 2 R8"}
    zipped = _zip(staff, pid)
    assert [n for n in zipped if "/Archive/" in n] and all(n.endswith("e2.pdf") for n in zipped if "/Archive/" in n)


@pytest.mark.no_office_auth
def test_archived_files_keep_their_bytes_and_direct_links_and_nothing_is_moved(app):
    from app import db
    from app.models.documents import Document, DocumentVersion

    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    old = file_pdf(world["owner"], "PROJECT", pid, "old.pdf", "old bytes", type_code="ESTIMATE", title="Roof Estimate R8")
    new = file_pdf(world["owner"], "PROJECT", pid, "new.pdf", "new bytes", type_code="ESTIMATE", title="Roof Estimate R9")
    ingest.add_version(new, Actor.of(world["owner"]), ingest.prepare_upload("new2.pdf", text_pdf("newest bytes")))
    docs = Document.query.order_by(Document.id).all()
    versions = DocumentVersion.query.order_by(DocumentVersion.id).all()
    before = ([(d.id, d.status, d.title, d.document_type, d.sensitivity) for d in docs],
              [(v.id, v.is_current, v.storage_key, v.sha256, v.byte_size, v.version_number) for v in versions])
    old_bytes = staff.get(f"/documents/{old.public_id}/file?download=1").data
    v1_bytes = staff.get(f"/documents/{new.public_id}/file?download=1&v=1").data
    cur_bytes = staff.get(f"/documents/{new.public_id}/file?download=1").data
    assert old_bytes.startswith(b"%PDF")
    assert old_bytes != v1_bytes != cur_bytes
    # Reading the project page, the tree and the zip changes nothing stored.
    staff.get(f"/projects/{pid}"); _tree(staff, pid); zipped = _zip(staff, pid)
    db.session.expire_all()
    after = ([(d.id, d.status, d.title, d.document_type, d.sensitivity) for d in Document.query.order_by(Document.id)],
             [(v.id, v.is_current, v.storage_key, v.sha256, v.byte_size, v.version_number)
              for v in DocumentVersion.query.order_by(DocumentVersion.id)])
    assert before == after
    # The zip carries every upload's exact bytes: old R8, R9 v1 and the current R9.
    archived = {n.rsplit("/", 1)[-1]: b for n, b in zipped.items() if "/Archive/" in n}
    assert archived["old.pdf"] == old_bytes and archived["v1 - new.pdf"] == v1_bytes
    assert [b for n, b in zipped.items() if n.endswith("/new2.pdf") and "/Archive/" not in n] == [cur_bytes]


@pytest.mark.no_office_auth
def test_archive_follows_the_same_access_as_documents(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    other = signed_in(app, ("other.docs@example.invalid", "other-docs-password", "x"))
    pid = world["project"].id
    old = file_pdf(world["owner"], "PROJECT", pid, "a.pdf", "old", type_code="ESTIMATE", title="Fence Estimate R1")
    file_pdf(world["owner"], "PROJECT", pid, "b.pdf", "new", type_code="ESTIMATE", title="Fence Estimate R2")
    internal_old = file_pdf(world["owner"], "PROJECT", pid, "c.pdf", "cost one", type_code="INTERNAL_FINANCIAL_SUMMARY",
                            title="Fence cost summary v1", sensitivity="FINANCIAL")
    file_pdf(world["owner"], "PROJECT", pid, "d.pdf", "cost two", type_code="INTERNAL_FINANCIAL_SUMMARY",
             title="Fence cost summary v2", sensitivity="FINANCIAL")
    # Another company sees none of it, by tree, zip or direct link.
    for url in (f"/projects/{pid}/documents/tree.json", f"/projects/{pid}/documents/folder.zip",
                f"/documents/{old.public_id}/file", f"/documents/{old.public_id}/file?v=1"):
        assert other.get(url).status_code in (403, 404), url
    # The internal older version stays in Archive's own do-not-share folder, never in the customer-facing part.
    archive = _tree(staff, pid)[filing.ARCHIVE]
    internal = [n for n in archive if n.get("kind") == "folder"]
    assert internal and internal[0]["name"] == filing.INTERNAL
    assert {n["title"] for n in internal[0]["children"]} == {"Fence cost summary v1"}
    assert all("cost" not in n["title"] for n in archive if n.get("kind") != "folder")
    zipped = _zip(staff, pid)
    assert any(n.endswith(f"/{filing.ARCHIVE}/{filing.INTERNAL}/c.pdf") for n in zipped)
    assert any(n.endswith(f"/{filing.INTERNAL}/d.pdf") and f"/{filing.ARCHIVE}/" not in n for n in zipped)
    # A crew member (field only) is turned away from the office Documents pages, the old versions included.
    crew = signed_in(app, ("crew.docs@example.invalid", "crew-docs-password", "x"))
    for url in (f"/projects/{pid}/documents/tree.json", f"/projects/{pid}/documents/folder.zip",
                f"/documents/{old.public_id}/file?v=1", f"/documents/{internal_old.public_id}/file"):
        r = crew.get(url)
        assert r.status_code in (302, 403, 404), url
        assert b"%PDF" not in r.data, url
