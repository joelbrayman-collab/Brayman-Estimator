"""V2-103 CSV accuracy: cost is only ever a Cost column (never Price), ambiguous or non-finite amounts are refused with a plain
message, cost and markup are visible in the preview, a browser's CRLF cannot break the confirm, legacy one-line addresses and
"+Plus Plumbing" survive export and re-import, and two simultaneous customer imports on separate database sessions add each
customer once. Forms are read with lxml. Synthetic only."""
from __future__ import annotations

import hashlib
import io
import threading
import time
from decimal import Decimal as M

import pytest
from lxml import html as lxml_html

from app import db
from app.models import Client
from app.models.cost_item import CostItem
from app.services import data_import as di
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_103_import_export import _count, _statuses, _upload
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401


def _preview_page(office, kind, text):
    return _upload(office, kind, text)


def _press_confirm(office, kind, page, *, crlf=False):
    """Read the confirm form from the preview exactly as served; post it the way a browser does (textarea newlines become CRLF)."""
    form = lxml_html.fromstring(page.data).xpath("//form[@data-import-confirm]")[0]
    data = {el.get("name"): (el.get("value") if el.tag == "input" else el.text or "") for el in form.xpath(".//input[@type='hidden']|.//textarea")}
    if crlf:
        data["csv_text"] = data["csv_text"].replace("\r\n", "\n").replace("\n", "\r\n")
    data["confirm"] = "yes"
    _fresh()
    return office.post(form.get("action"), data=data)


def test_price_is_never_read_as_cost(co):
    office, org = co["office"], co["org"]
    both = "Code,Name,Category,Unit,Price,Cost\nP-1,Stud,Material,ea,125,100\n"
    page = _preview_page(office, "pricebook", both)
    assert page.status_code == 200 and b"selling price is not read as cost" in page.data
    row = lxml_html.fromstring(page.data).xpath("//tr[@data-line='2']/td/text()")
    assert "100.00" in row and "125.00" not in row
    assert b"Added 1." in _press_confirm(office, "pricebook", page).data
    assert CostItem.query.filter_by(organization_id=org, code="P-1").one().unit_cost == M("100.00")

    only_price = "Code,Name,Category,Unit,Price\nP-2,Stud,Material,ea,125\n"
    refused = _preview_page(office, "pricebook", only_price)
    assert refused.status_code == 400 and b"Price column but no Cost column" in refused.data

    twice = "Code,Name,Category,Unit,Cost,Unit Cost\nP-3,Stud,Material,ea,1,2\n"
    r = _preview_page(office, "pricebook", twice)
    assert r.status_code == 400 and b"Two columns look like" in r.data
    assert CostItem.query.filter_by(organization_id=org, code="P-3").count() == 0


@pytest.mark.parametrize("cost,ok", [
    ('"4,50"', False), ('"1,234.50"', True), ("4.50", True), ("$4.50", True), ("4.505", False), ("1e5", False), ("NaN", False),
    ("Infinity", False), ("-3", False), ("99999999999", False), ("1.234,50", False), ("abc", False), ("", False), ("0", True),
])
def test_cost_is_exact_or_refused_never_guessed(co, cost, ok):
    office, org = co["office"], co["org"]
    page = _preview_page(office, "pricebook", f"Code,Name,Category,Unit,Cost\nX-1,Thing,Material,ea,{cost}\n")
    assert page.status_code == 200  # a bad amount is a row problem, never a crash
    status = _statuses(page)[2]
    assert status == ("NEW" if ok else "ERROR"), (cost, status)
    if ok:
        _press_confirm(office, "pricebook", page)
        expected = {"\"1,234.50\"": "1234.50", "4.50": "4.50", "$4.50": "4.50", "0": "0.00"}[cost]
        assert CostItem.query.filter_by(organization_id=org, code="X-1").one().unit_cost == M(expected)
    else:
        assert CostItem.query.filter_by(organization_id=org, code="X-1").count() == 0
    if cost == '"4,50"':
        assert b"ambiguous" in page.data


def test_preview_shows_cost_and_markup_and_survives_crlf_bom_and_retry_to_a_quote(co):
    office, org = co["office"], co["org"]
    body = "Code,Name,Category,Unit,Cost,Markup\r\nQ-1,Nails,Material,box,12.5,15\r\n"
    page = _preview_page(office, "pricebook", "\ufeff" + body)
    cells = lxml_html.fromstring(page.data).xpath("//tr[@data-line='2']/td/text()")
    assert "12.50" in cells and "15.00" in cells, cells
    # Desktop and mobile must identify each amount in the same column.
    preview = lxml_html.fromstring(page.data)
    headings = preview.xpath("//table[@data-import-rows]/thead//th/text()")
    row = preview.xpath("//tr[@data-line='2']/td")
    for label, expected in (("Unit cost", "12.50"), ("Default markup percent", "15.00")):
        cell = row[headings.index(label)]
        assert cell.get("data-label") == label and cell.text_content().strip() == expected
    done = _press_confirm(office, "pricebook", page, crlf=True)       # browser CRLF in the textarea
    assert done.status_code == 200 and b"Added 1." in done.data
    again = _preview_page(office, "pricebook", body.replace("\r\n", "\n"))
    assert b"nothing new to add" in again.data
    assert _count(CostItem, org) == 1
    # a LF-only file previewed, the same file as CRLF confirmed, and vice versa: the same hash
    assert di.preview("pricebook", org, body).sha256 == di.preview("pricebook", org, "\ufeff" + body.replace("\r\n", "\n")).sha256
    retry = di.apply("pricebook", org, body.replace("\r\n", "\n"), di.preview("pricebook", org, body).sha256)
    assert retry["created"] == 0

    # the imported item, with its cost and markup, on a real quote screen
    from app.services import create_estimate
    from app.services.estimate_builder import create_section
    estimate = create_estimate(project_id=co["project"].id, estimate_number="EST-RB-0200", title="Csv", organization_id=org)
    create_section(estimate.current_version, name="S")
    db.session.commit()
    url = f"/estimates/{estimate.id}/versions/{estimate.current_version.id}"
    _fresh()
    tree = lxml_html.fromstring(office.get(url).data)
    form = next(f for f in tree.xpath("//form") if (f.get("action") or "").endswith("/items/new") and f.xpath(".//select[@name='cost_item_id']"))
    item = CostItem.query.filter_by(organization_id=org, code="Q-1").one()
    assert str(item.id) in form.xpath(".//select[@name='cost_item_id']/option/@value")
    data = {el.get("name"): el.get("value") or "" for el in form.xpath(".//input[@name]") if el.get("type") != "submit"}
    data.update(cost_item_id=str(item.id), quantity="2")
    _fresh()
    assert office.post(form.get("action"), data=data, follow_redirects=True).status_code == 200
    from app.models import EstimateLineItem
    line = EstimateLineItem.query.filter_by(cost_item_id=item.id).one()
    assert M(str(line.unit_cost)) == M("12.50") and M(str(line.quantity)) == M("2")


def test_legacy_one_line_address_and_plus_name_round_trip_without_duplicates(co):
    office, org = co["office"], co["org"]
    legacy = Client(organization_id=org, name="Old Timer", email="old@example.invalid", address="77 Old Mill Rd, Pembroke ON K8A 1A1")
    plus = Client(organization_id=org, name="+Plus Plumbing", email="plus@example.invalid")
    minus = Client(organization_id=org, name="-Dash Co", email="", notes="=cmd|' /C calc'!A0")
    db.session.add_all([legacy, plus, minus])
    db.session.commit()
    _fresh()
    text = office.get("/settings/data/customers/export.csv").data.decode()
    assert "77 Old Mill Rd, Pembroke ON K8A 1A1" in text            # the one-line address is not lost
    assert "'+Plus Plumbing" in text and "'-Dash Co" in text and "'=cmd" in text  # formula safety kept
    before = _count(Client, org)
    page = _preview_page(office, "customers", text)
    assert set(_statuses(page).values()) == {"EXISTS"}, _statuses(page)
    done = _press_confirm(office, "customers", page) if lxml_html.fromstring(page.data).xpath("//form[@data-import-confirm]") else None
    assert done is None and _count(Client, org) == before
    assert di.apply("customers", org, text, di.preview("customers", org, text).sha256)["created"] == 0
    assert _count(Client, org) == before
    # a fresh company: the exported file carries the legacy address and the plus name across, once
    from app.models import Organization
    other = Organization.query.filter(Organization.id != org).first().id
    out = di.apply("customers", other, text, di.preview("customers", other, text).sha256)
    assert out["created"] >= 3
    moved = Client.query.filter_by(organization_id=other, name="+Plus Plumbing").one()
    assert Client.query.filter_by(organization_id=other, name="Old Timer").one().address == "77 Old Mill Rd, Pembroke ON K8A 1A1"
    assert Client.query.filter_by(organization_id=other, name="-Dash Co").one().notes.startswith("=cmd")
    assert moved is not None


# --------------------------------------------------------------------------- simultaneous imports, separate sessions
CUSTOMERS = "name,email\nAda One,ada1@example.invalid\nBea Two,bea2@example.invalid\nCy Three,cy3@example.invalid\n"


@pytest.fixture
def file_app(tmp_path):
    from app import create_app
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'overlap.db'}",
                              "SECRET_KEY": "k", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        from app.services.organizations import ensure_default_organization
        ensure_default_organization()
        db.session.commit()
        db.session.remove()
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


def _overlap(application, files, slow=0.4):
    """Each file is imported by its own thread = its own app context, session and connection. Each takes its preview after a
    short pause, so both are looking at the company before either has saved."""
    real_preview = di.preview
    results, errors = {}, []
    start = threading.Barrier(len(files))

    def slow_preview(*a, **k):
        out = real_preview(*a, **k)
        time.sleep(slow)
        return out

    def run(n, text):
        with application.app_context():
            try:
                start.wait(5)
                results[n] = di.apply("customers", "ORG-001", text, real_preview("customers", "ORG-001", text).sha256)
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))
            finally:
                db.session.remove()

    di.preview = slow_preview
    try:
        threads = [threading.Thread(target=run, args=(n, t)) for n, t in enumerate(files)]
        [t.start() for t in threads]
        [t.join(30) for t in threads]
    finally:
        di.preview = real_preview
    return results, errors


def _names(application):
    with application.app_context():
        out = sorted(c.name for c in Client.query.filter_by(organization_id="ORG-001"))
        db.session.remove()
        return out


def test_overlapping_customer_imports_on_separate_sessions_add_each_customer_once(file_app):
    results, errors = _overlap(file_app, [CUSTOMERS, CUSTOMERS])
    assert not errors, errors
    assert sorted(r["created"] for r in results.values()) == [0, 3]
    assert _names(file_app) == ["Ada One", "Bea Two", "Cy Three"]


def test_overlapping_files_that_share_one_customer(file_app):
    a = "name,email\nAda One,ada1@example.invalid\nBea Two,bea2@example.invalid\n"
    b = "name,email\nBea Two,bea2@example.invalid\nCy Three,cy3@example.invalid\n"
    results, errors = _overlap(file_app, [a, b])
    assert not errors, errors
    assert _names(file_app) == ["Ada One", "Bea Two", "Cy Three"]
    assert sum(r["created"] for r in results.values()) == 3


def test_without_the_lock_the_same_overlap_does_duplicate(file_app, monkeypatch):
    """Guards the test itself: with the write lock switched off the overlap really creates duplicates."""
    monkeypatch.setattr(di, "_lock_organization", lambda org: None)
    results, errors = _overlap(file_app, [CUSTOMERS, CUSTOMERS])
    names = _names(file_app)
    assert errors or len(names) > 3, "the overlap did not reproduce; the lock test proves nothing"


# --------------------------------------------------------------------------- malformed rows: refused, never reshaped
def _confirm_posted(office, kind, text):
    """Post straight to confirm with the file's own hash (what a retry or a hand-made request would send)."""
    _fresh()
    return office.post(f"/settings/data/{kind}/import/confirm",
                       data={"csv_text": text, "sha256": hashlib.sha256(di.canonical(text).encode()).hexdigest(), "confirm": "yes"},
                       follow_redirects=True)


@pytest.mark.parametrize("row,why", [
    ("X-1,Thing,Material,ea,4,50", "6 values but the header has 5"),
    ("X-1,Thing,Material,ea,1,250.00,15", "7 values"),
    ("X-1,Thing,Material", "3 values but the header has 5"),
])
def test_unquoted_commas_and_short_rows_are_refused_not_reshaped(co, row, why):
    office, org = co["office"], co["org"]
    text = "Code,Name,Category,Unit,Cost\n" + row + "\n"
    page = _preview_page(office, "pricebook", text)
    assert page.status_code == 200 and _statuses(page) == {2: "ERROR"} and why.encode() in page.data
    assert b"must be in quotes" in page.data
    done = _confirm_posted(office, "pricebook", text)
    assert b"Added 0." in done.data and CostItem.query.filter_by(organization_id=org, code="X-1").count() == 0


def test_cost_and_markup_columns_with_an_unquoted_thousands_comma_are_not_read_as_1_and_250(co):
    office, org = co["office"], co["org"]
    text = "Code,Name,Category,Unit,Cost,Markup\nY-1,Thing,Material,ea,1,250.00,15\nY-2,Fine,Material,ea,\"1,250.00\",15\n"
    page = _preview_page(office, "pricebook", text)
    assert _statuses(page) == {2: "ERROR", 3: "NEW"}
    _confirm_posted(office, "pricebook", text)
    assert CostItem.query.filter_by(organization_id=org, code="Y-1").count() == 0
    quoted = CostItem.query.filter_by(organization_id=org, code="Y-2").one()   # a quoted comma is protected
    assert (quoted.unit_cost, quoted.default_markup_percent) == (M("1250.00"), M("15.00"))
    again = _confirm_posted(office, "pricebook", text)                          # retry: nothing more, still no Y-1
    assert b"Added 0." in again.data and CostItem.query.filter_by(organization_id=org).count() == 1


def test_unclosed_quote_is_a_plain_file_error_at_preview_and_confirm(co):
    office, org = co["office"], co["org"]
    text = 'Code,Name,Category,Unit,Cost\nZ-1,"Thing,Material,ea,4.50\nZ-2,Other,Material,ea,2.00\n'
    page = _preview_page(office, "pricebook", text)
    assert page.status_code == 400 and b"not valid CSV" in page.data and b"every quote is closed" in page.data
    done = _confirm_posted(office, "pricebook", text)
    assert b"not valid CSV" in done.data and CostItem.query.filter_by(organization_id=org).count() == 0


def test_a_huge_cell_under_the_file_cap_is_a_row_message_not_a_crash(co):
    office, org = co["office"], co["org"]
    big = "x" * 140_000
    text = f'name,email,notes\nBig Notes Co,big@example.invalid,"{big}"\nFine Co,fine@example.invalid,ok\n'
    assert len(text) < di.MAX_BYTES
    page = _preview_page(office, "customers", text)
    assert page.status_code == 200 and _statuses(page) == {2: "ERROR", 3: "NEW"} and b"longer than 10,000" in page.data
    done = _confirm_posted(office, "customers", text)
    assert b"Added 1." in done.data
    assert Client.query.filter_by(organization_id=org, name="Big Notes Co").count() == 0
    assert Client.query.filter_by(organization_id=org, name="Fine Co").count() == 1
    assert b"Added 0." in _confirm_posted(office, "customers", text).data         # retry adds nothing
    # a name that would be silently cut off is refused too
    long_name = f"name\n{'N' * 200}\n"
    assert _statuses(_preview_page(office, "customers", long_name)) == {2: "ERROR"}


def test_quoted_commas_semicolon_and_tab_files_still_read(co):
    office = co["office"]
    assert _statuses(_preview_page(office, "customers", 'name,notes\n"Smith, John","a, b, c"\n')) == {2: "NEW"}
    assert _statuses(_preview_page(office, "customers", "name;email\nSemi Co;semi@example.invalid\n")) == {2: "NEW"}
    assert _statuses(_preview_page(office, "customers", "name\temail\nTab Co\ttab@example.invalid\n")) == {2: "NEW"}
