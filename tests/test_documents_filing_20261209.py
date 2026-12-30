from types import SimpleNamespace as NS

from app.services.documents import filing as f


def test_subfolders():
    assert f.subfolder_for("INTERNAL_FINANCIAL_SUMMARY", "ECONOMICS") == f.INTERNAL
    assert f.subfolder_for("ESTIMATE", "STANDARD", "02_Allen_Jacques_Internal_Detailed_Cost_Breakdown") == f.INTERNAL
    assert f.subfolder_for("ESTIMATE", "STANDARD", "03_Customer_Facing_Estimate") == f.CUSTOMER
    assert f.subfolder_for("SUPPLIER_QUOTE") == f.QUOTES
    assert f.subfolder_for("PHOTO") == f.PHOTOS
    assert f.subfolder_for("SOMETHING_NEW") == f.OTHER


def test_project_path():
    p = NS(project_number="BC-2026-0005", name="Allen Jacques - Detached Garage", status="Estimating",
           operating_state="ACTIVE", created_at=None)
    assert f.project_root(p) == ["A. PROJECTS", "2026", "1 - Estimates", "BC-2026-0005 - Allen Jacques - Detached Garage"]
    assert f.document_path(p, "SUPPLIER_QUOTE", "STANDARD", "Taylor", "Taylor: quote?.pdf").endswith(
        "Source Quotes & Purchases/Taylor quote.pdf")


def test_stages():
    assert f.stage_for(NS(status="Lost", operating_state="ACTIVE")) == "4 - Lost"
    assert f.stage_for(NS(status="Active", operating_state="CLOSED")) == "3 - Completed"
    assert f.stage_for(NS(status="In Progress", operating_state="ACTIVE")) == "2 - Booked"


import pytest

from tests.documents_support import STAFF, app, make_world, signed_in  # noqa: F401


@pytest.mark.no_office_auth
def test_finder_pages(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    page = staff.get(f"/projects/{pid}/documents").get_data(as_text=True)
    assert "data-finder" in page and "INTERNAL - DO NOT SHARE" in page and "Source Quotes" in page
    assert "data-documents-back-to-project" in page
    assert "data-documents-upload" in page
    listing = staff.get(f"/projects/{pid}/documents?view=list").get_data(as_text=True)
    assert '?view=list&amp;status=ARCHIVED' in listing
    archived = staff.get(f"/projects/{pid}/documents?view=list&status=ARCHIVED").get_data(as_text=True)
    assert '<strong aria-current="page">Archived</strong>' in archived and 'No archived documents here.' in archived
    assert '?view=list&amp;status=ACTIVE' in archived and '?view=list&amp;status=ALL' in archived
    assert 'data-documents-finder-page' not in archived
    assert 'data-finder-up' in page
    tree = staff.get(f"/projects/{pid}/documents/tree.json").get_json()
    assert [n["name"] for n in tree] == list(f.SUBFOLDERS)
    company = staff.get("/documents").get_data(as_text=True)
    assert "A. PROJECTS" in company and "data-finder" in company
    assert staff.get("/documents?q=x").status_code == 200  # search keeps its list page


@pytest.mark.no_office_auth
def test_folder_zip(app):
    import io
    import zipfile
    world = make_world()
    staff = signed_in(app, STAFF)
    response = staff.get(f"/projects/{world['project'].id}/documents/folder.zip")
    assert response.status_code == 200 and response.mimetype == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(response.data)).namelist()
    assert any(n.endswith("/INTERNAL - DO NOT SHARE/") for n in names)
    assert len([n for n in names if n.endswith("/")]) == len(f.SUBFOLDERS)


@pytest.mark.no_office_auth
def test_zip_never_returns_an_incomplete_project(app, monkeypatch):
    from app.routes import documents
    from tests.documents_support import file_pdf

    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    url = f"/projects/{pid}/documents/folder.zip"
    for name in ("first", "second"):
        file_pdf(world["staff"], "PROJECT", pid, name + ".pdf", name)
    read = documents.read_version_bytes

    def missing(version):
        if version.original_filename == "first.pdf":
            raise documents.DocumentUnavailable("private-sentinel")
        return read(version)

    with monkeypatch.context() as patch:
        patch.setattr(documents, "read_version_bytes", missing)
        response = staff.get(url, follow_redirects=True)
        assert response.mimetype == "text/html" and b"No folder was downloaded" in response.data
        assert b"private-sentinel" not in response.data
    assert staff.get(url).mimetype == "application/zip"
    monkeypatch.setattr(documents, "search", lambda *args, **kwargs: NS(total=501, rows=[None] * 500))
    response = staff.get(url)
    assert response.status_code == 302 and "view=list" in response.location
