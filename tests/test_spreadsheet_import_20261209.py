import functools
import io
from decimal import Decimal

import pytest

from app import db
from app.models import ChangeOrder, Estimate
from app.services import spreadsheet_import as si
from app.services.documents.ingest import Actor, file_document, prepare_upload
from tests.documents_support import ORG, STAFF, TODAY, app, ctx, make_world, signed_in  # noqa: F401


@functools.lru_cache(maxsize=None)
def tes_bytes(*, sheet="House TES"):
    # Cached: openpyxl and zip stamp the current second, so two builds across a second boundary differed and
    # "the same file uploaded twice" failed intermittently (full Mac run, 24 Dec 2026). One build per sheet name.
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    ws["B2"], ws["C4"] = "THICKENED EDGE SLAB", "Test Customer"
    rows = [(14, "32 MPA Concrete", 22, "Meters", 5060), (19, "Rebar", 54, "Pieces", 1404), (20, "Stone", 0, "Tons", 0),
            (28, "Chairs/Caps", None, "Pieces", 500)]
    for r, d, q, u, a in rows:
        ws.cell(r, 2, d), ws.cell(r, 6, q), ws.cell(r, 7, u), ws.cell(r, 8, a)
    ws["B36"] = "LABOUR"
    for r, d, h, a in [(38, "Install Forms", 96, 4800), (40, "Pour Concrete", 40, 2500)]:
        ws.cell(r, 2, d), ws.cell(r, 6, h), ws.cell(r, 7, "Hours"), ws.cell(r, 8, a)
    ws["G45"], ws["H45"] = "Sub-Total ", 14264
    ws["G46"], ws["H46"] = "Margin", 2139.6
    ws["G47"], ws["H47"] = "TOTAL", 16403.6
    ws["G48"], ws["H48"] = "HST", 2132.468
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parse_tes():
    parsed = si.parse_tes(tes_bytes())
    assert [l["description"] for l in parsed["lines"]] == ["32 MPA Concrete", "Rebar", "Chairs/Caps", "Install Forms",
                                                           "Pour Concrete"]  # zero-priced Stone left out
    assert parsed["subtotal"] == Decimal("14264.00") and parsed["margin"] == Decimal("2139.60")
    assert parsed["margin_percent"] == Decimal("15.00") and parsed["total"] == Decimal("16403.60")
    labour = [l for l in parsed["lines"] if l["kind"] == "labour"]
    assert labour[0]["unit"] == "hr" and labour[0]["amount"] == Decimal("4800.00")
    assert any("Chairs/Caps" in w for w in parsed["warnings"])  # no quantity -> entered as 1


def test_parse_rejects_other_workbooks():
    with pytest.raises(si.SpreadsheetImportError):
        si.parse_tes(tes_bytes(sheet="Other"))
    with pytest.raises(si.SpreadsheetImportError):
        si.parse_tes(b"not a workbook")


def _file(world, filename, data):
    staff = world["staff"] if "staff" in world else None
    from app.models.user import User
    user = User.query.filter_by(email=STAFF[0]).one()
    return file_document(ORG, Actor.of(user), blob=prepare_upload(filename, data),
                         context=ctx("PROJECT", world["project"].id, ORG), today=TODAY)


@pytest.mark.no_office_auth
def test_picker_preview_and_change_order(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    doc = _file(world, "Garage slab TES.xlsx", tes_bytes())
    _file(world, "plan.pdf", b"%PDF-1.4 x") if False else None
    picker = staff.get(f"/projects/{pid}/estimate/spreadsheet").get_data(as_text=True)
    assert "data-spreadsheet-picker" in picker and "Garage slab TES" in picker
    assert "data-update-estimate-spreadsheet" in staff.get(f"/projects/{pid}").get_data(as_text=True)
    url = f"/projects/{pid}/estimate/spreadsheet/{doc.public_id}"
    preview = staff.get(url).get_data(as_text=True)
    assert "data-spreadsheet-preview" in preview and "Generate Change Order" in preview
    assert ChangeOrder.query.count() == 0  # nothing happens until Yes / Generate Change Order is clicked
    staff.post(url, data={"choice": "no"})
    assert ChangeOrder.query.count() == 0
    staff.post(url, data={"choice": "change_order"})
    order = ChangeOrder.query.one()
    assert order.status == "Draft" and len(order.items) == 5


@pytest.mark.no_office_auth
def test_locked_estimate_warning_and_new_version(app):
    from app.services import clone_current_version  # noqa: F401
    from app.services.estimates import create_estimate

    world = make_world()
    staff = signed_in(app, STAFF)
    project = world["project"]
    estimate = create_estimate(project_id=project.id, estimate_number="EST-T-1", title="Garage")
    v1 = estimate.current_version
    v1.is_locked = True
    db.session.commit()
    doc = _file(world, "TES.xlsm", tes_bytes())
    url = f"/projects/{project.id}/estimate/spreadsheet/{doc.public_id}"
    page = staff.get(url).get_data(as_text=True)
    assert si.LOCKED_WARNING in page and "Generate Change Order" in page
    staff.post(url, data={"choice": "new_version"})
    db.session.expire_all()
    estimate = db.session.get(Estimate, estimate.id)
    assert len(estimate.versions) == 2
    assert v1.is_locked and not [s for s in v1.sections if s.name == "Thickened Edge Slab"]
    new = max(estimate.versions, key=lambda v: v.version_number)
    section = [s for s in new.sections if s.name == "Thickened Edge Slab"]
    assert section and len(section[0].line_items) == 5


def test_labour_repriced_at_company_rate():
    parsed = si.parse_tes(tes_bytes())
    fixed = si.with_labour_rate(parsed, Decimal("75"))
    labour = [l for l in fixed["lines"] if l["kind"] == "labour"]
    assert [l["amount"] for l in labour] == [Decimal("7200.00"), Decimal("3000.00")]  # 96 h and 40 h at $75
    assert fixed["subtotal"] == Decimal("14264") - Decimal("7300") + Decimal("10200")
    assert fixed["margin"] == (fixed["subtotal"] * Decimal("0.15")).quantize(Decimal("0.01"))
    assert si.with_labour_rate(parsed, None) is parsed


@pytest.mark.no_office_auth
def test_upload_from_computer_files_then_previews(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    page = staff.get(f"/projects/{pid}/estimate/spreadsheet").get_data(as_text=True)
    assert "data-spreadsheet-upload" in page and 'type="file"' in page
    url = f"/projects/{pid}/estimate/spreadsheet/upload"
    bad = staff.post(url, data={"file": (io.BytesIO(b"x"), "notes.txt")}, content_type="multipart/form-data")
    assert bad.status_code == 302 and ChangeOrder.query.count() == 0
    ok = staff.post(url, data={"file": (io.BytesIO(tes_bytes()), "My TES.xlsx")}, content_type="multipart/form-data")
    assert ok.status_code == 302 and "/estimate/spreadsheet/" in ok.headers["Location"]
    assert "data-spreadsheet-preview" in staff.get(ok.headers["Location"]).get_data(as_text=True)
    again = staff.post(url, data={"file": (io.BytesIO(tes_bytes()), "My TES.xlsx")}, content_type="multipart/form-data")
    assert again.headers["Location"] == ok.headers["Location"]  # same file: no second copy
    assert ChangeOrder.query.count() == 0  # uploading never changes the estimate


@pytest.mark.no_office_auth
def test_import_failure_keeps_diagnostics_private_and_does_not_retry(app, monkeypatch):
    world = make_world()
    staff = signed_in(app, STAFF)
    doc = _file(world, "Review.xlsx", tes_bytes())
    path = f"/projects/{world['project'].id}/estimate/spreadsheet/{doc.public_id}?rate=sheet"
    calls = []

    def failure(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("synthetic-internal-detail")

    monkeypatch.setattr(si, "apply_import", failure)
    response = staff.post(path, data={"choice": "change_order"})
    assert response.status_code == 303 and response.location.endswith(path)
    preview = staff.get(path).data
    assert b"Check the project" in preview and b"synthetic-internal-detail" not in preview
    assert b'data-label="Amount"' in preview and b'data-label="Cost each"' in preview
    staff.get(path)
    assert calls == [1] and ChangeOrder.query.count() == 0
