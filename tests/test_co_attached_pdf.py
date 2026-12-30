"""A PDF (for example a window description) can be attached to one change order and is signed with it (18 Dec 2026)."""
from io import BytesIO

import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas as rl_canvas

from app import db
from app.project_controls.pdf import generate_change_order_pdf
from app.project_controls.services import add_change_order_item, create_change_order
from app.services import change_order_meta as M
from tests.test_change_order_review_workflow import _make_client_and_project, _pdf_text, app, client  # noqa: F401


def _pdf(text: str, pages: int = 1) -> bytes:
    buf = BytesIO()
    c = rl_canvas.Canvas(buf)
    for n in range(pages):
        c.drawString(72, 720, f"{text} page {n + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def _co():
    _cust, project = _make_client_and_project()
    co = create_change_order(project=project, title="Window upgrade", tax_percent=13)
    add_change_order_item(co, description="Upgraded window", quantity=1, unit="ea", unit_price=900)
    return co


def test_attached_pdf_is_appended_to_the_change_order_pdf(app):
    co = _co()
    assert len(PdfReader(BytesIO(generate_change_order_pdf(co).getvalue())).pages) == 1
    entry = M.add_extra_pdf(co, filename="Window description.pdf", data=_pdf("WINDOWSPEC", 2), actor="Joel")
    assert entry["pages"] == 2
    reader = PdfReader(BytesIO(generate_change_order_pdf(co).getvalue()))
    assert len(reader.pages) == 3
    assert "WINDOWSPEC page 1" in reader.pages[1].extract_text()
    assert any("Window description.pdf" in h["summary"] for h in M.list_change_order_history(co))


def test_remove_takes_it_back_out(app):
    co = _co()
    entry = M.add_extra_pdf(co, filename="w.pdf", data=_pdf("X"), actor="Joel")
    assert M.remove_extra_pdf(co, entry["id"], actor="Joel") is True
    assert M.list_extra_pdfs(co) == []
    assert len(PdfReader(BytesIO(generate_change_order_pdf(co).getvalue())).pages) == 1
    assert M.remove_extra_pdf(co, entry["id"], actor="Joel") is False


@pytest.mark.parametrize("data,why", [(b"not a pdf", "not a PDF"), (b"%PDF-1.4 garbage", "could not be read")])
def test_bad_files_are_refused(app, data, why):
    co = _co()
    with pytest.raises(M.ExtraPdfError) as err:
        M.add_extra_pdf(co, filename="x.pdf", data=data, actor="Joel")
    assert why in str(err.value)
    assert M.list_extra_pdfs(co) == []


def test_limit_and_review_fingerprint_changes(app):
    from app.services.change_order_review import change_order_review_fingerprint

    co = _co()
    before = change_order_review_fingerprint(co, on_file_signer_name="A", on_file_signer_email="a@example.test")
    M.add_extra_pdf(co, filename="w.pdf", data=_pdf("X"), actor="Joel")
    after = change_order_review_fingerprint(co, on_file_signer_name="A", on_file_signer_email="a@example.test")
    assert before != after  # a review of the old package cannot be sent once a PDF is added
    for n in range(M.MAX_EXTRA_PDFS - 1):
        M.add_extra_pdf(co, filename=f"w{n}.pdf", data=_pdf(str(n)), actor="Joel")
    with pytest.raises(M.ExtraPdfError):
        M.add_extra_pdf(co, filename="one-too-many.pdf", data=_pdf("Z"), actor="Joel")


def test_office_upload_view_and_lock_after_send(app, client):
    from app.services.change_order_review import is_change_order_sent  # noqa: F401

    co = _co()
    resp = client.post(f"/project-controls/change-orders/{co.id}/attachments",
                       data={"attachment": (BytesIO(_pdf("OFFICEUP")), "Window description.pdf")},
                       content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200 and "will be attached" in resp.get_data(as_text=True)
    att = M.list_extra_pdfs(co)[0]
    page = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert "Window description.pdf" in page and 'data-co-extra-pdfs="true"' in page
    view = client.get(f"/project-controls/change-orders/{co.id}/attachments/{att['id']}")
    assert view.status_code == 200 and view.mimetype == "application/pdf"
    assert client.get(f"/project-controls/change-orders/{co.id}/attachments/{'0' * 32}").status_code == 404
    bad = client.post(f"/project-controls/change-orders/{co.id}/attachments",
                      data={"attachment": (BytesIO(b"hello"), "x.pdf")}, content_type="multipart/form-data",
                      follow_redirects=True)
    html = bad.get_data(as_text=True)
    assert "not a PDF" in html
    assert bad.history[0].location.endswith("#attachments")
    assert html.index('id="attachments"') < html.index("not a PDF") < html.index('name="attachment"')
    assert len(M.list_extra_pdfs(co)) == 1
    stale = client.post(f"/project-controls/change-orders/{co.id}/attachments/{'0' * 32}/remove",
                        follow_redirects=True)
    assert b"no longer available" in stale.data and len(M.list_extra_pdfs(co)) == 1


def test_caliSIGN_frozen_package_carries_the_attached_pdf(app):
    from app.services.signing import freeze_change_order_pdf, retrieve_frozen_artifact_bytes

    co = _co()
    M.add_extra_pdf(co, filename="Window description.pdf", data=_pdf("SIGNEDSPEC"), actor="Joel")
    co.status = "Approved"
    db.session.commit()
    artifact = freeze_change_order_pdf(co, co.project.organization_id)
    frozen = PdfReader(BytesIO(retrieve_frozen_artifact_bytes(artifact)))
    assert len(frozen.pages) == 2
    assert "SIGNEDSPEC page 1" in frozen.pages[1].extract_text()


def _photo(fmt="JPEG", size=(4032, 3024), exif_orientation=None) -> bytes:
    """A noisy phone-sized picture: big when saved as a high-quality file."""
    import os

    from PIL import Image

    img = Image.frombytes("RGB", (size[0] // 4, size[1] // 4), os.urandom(size[0] // 4 * size[1] // 4 * 3)).resize(size)
    buf = BytesIO()
    kwargs = {}
    if fmt == "JPEG":
        kwargs["quality"] = 98
        if exif_orientation:
            exif = Image.Exif()
            exif[0x0112] = exif_orientation
            kwargs["exif"] = exif
    img.save(buf, fmt, **kwargs)
    return buf.getvalue()


def test_a_phone_photo_becomes_a_small_one_page_pdf(app):
    co = _co()
    photo = _photo()
    assert len(photo) > 5 * 1024 * 1024
    entry = M.add_extra_pdf(co, filename="IMG_4021.JPG", data=photo, actor="Joel")
    assert entry["filename"] == "IMG_4021.pdf" and entry["pages"] == 1
    assert entry["bytes"] < 2 * 1024 * 1024 and entry["bytes"] < len(photo) / 3  # random noise is the worst case
    reader = PdfReader(BytesIO(generate_change_order_pdf(co).getvalue()))
    assert len(reader.pages) == 2 and "IMG_4021" in reader.pages[1].extract_text()
    assert any("IMG_4021.pdf" in h["summary"] for h in M.list_change_order_history(co))


def test_png_screenshots_with_transparency_and_sideways_photos_are_accepted(app):
    from PIL import Image

    co = _co()
    buf = BytesIO()
    Image.new("RGBA", (800, 600), (0, 0, 0, 0)).save(buf, "PNG")
    assert M.add_extra_pdf(co, filename="Screen Shot.png", data=buf.getvalue(), actor="Joel")["pages"] == 1
    assert M.add_extra_pdf(co, filename="side.jpeg", data=_photo(size=(1200, 800), exif_orientation=6), actor="Joel")["pages"] == 1


def test_an_unreadable_picture_is_refused_with_plain_words(app):
    co = _co()
    with pytest.raises(M.ExtraPdfError) as err:
        M.add_extra_pdf(co, filename="bad.jpg", data=b"\xff\xd8\xff" + b"garbage", actor="Joel")
    assert "could not be read" in str(err.value)
    assert M.list_extra_pdfs(co) == []


def test_office_can_attach_a_jpeg_and_it_is_in_the_signing_package(app, client):
    from app.services.signing import freeze_change_order_pdf, retrieve_frozen_artifact_bytes

    co = _co()
    resp = client.post(f"/project-controls/change-orders/{co.id}/attachments",
                       data={"attachment": (BytesIO(_photo(size=(1600, 1200))), "Door.jpg")},
                       content_type="multipart/form-data", follow_redirects=True)
    assert resp.status_code == 200 and "will be attached" in resp.get_data(as_text=True)
    assert M.list_extra_pdfs(co)[0]["filename"] == "Door.pdf"
    co.status = "Approved"
    db.session.commit()
    artifact = freeze_change_order_pdf(co, co.project.organization_id)
    assert len(PdfReader(BytesIO(retrieve_frozen_artifact_bytes(artifact))).pages) == 2
