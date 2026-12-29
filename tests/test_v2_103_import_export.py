"""V2-103 / V2-032: Office loads customers and a pricebook from CSV on the real screens (preview, explicit confirmation,
duplicate-safe retry), the imported pricebook item is used on a real quote screen, and the scoped export is exercised.
Forms are read with lxml (the locked parser), never bs4. Synthetic only."""
from __future__ import annotations

import io
from decimal import Decimal as M
from urllib.parse import urljoin

import pytest
from lxml import html as lxml_html

from app import db
from app.models import Client
from app.models.cost_item import CostItem
from app.services import data_import as di
from app.services import create_estimate
from app.services.estimate_builder import create_section
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401

CUSTOMERS = (
    "Customer Display Name,Email,Phone,Street,City,Province,Postal Code,Balance\n"
    "Ada Lovelace,ada@example.invalid,613-555-0101,1 Test Rd,Ottawa,Ontario,k1a0b1,0\n"
    "Bob Builder,bob@example.invalid,,,,,,\n"
    "Bad Email,not-an-email,,,,,,\n"
    "=HYPERLINK(\"x\"),eve@example.invalid,,,,,,\n"
)
PRICEBOOK = (
    "Item Code,Name,Type,Unit,Cost,Markup,Vendor\n"
    "IMP-001,2x4 stud 8ft,Material,ea,\"$4.50\",20,Lumber Yard\n"
    "IMP-002,Framer day,Labour,hr,55,0,\n"
    "IMP-003,Mystery,Magic,ea,1,0,\n"
    "IMP-004,No cost,Material,ea,,0,\n"
    "imp-001,Repeat of first,Material,ea,9,0,\n"
)


def _form(client, url, ends):
    _fresh()
    page = client.get(url, follow_redirects=True)
    assert page.status_code == 200, (url, page.status_code)
    tree = lxml_html.fromstring(page.data)
    form = next((f for f in tree.xpath("//form") if (f.get("action") or url).split("?")[0].endswith(ends)), None)
    assert form is not None, f"{url} has no form posting to …{ends}"
    data = {}
    for el in form.xpath(".//input[@name]|.//textarea[@name]"):
        if el.get("type") in ("checkbox", "radio", "file", "submit"):
            continue
        data[el.get("name")] = el.get("value") if el.tag == "input" else (el.text or "")
    return form, data, urljoin(url, form.get("action") or url)


def _upload(client, kind, text):
    _fresh()
    return client.post(f"/settings/data/{kind}/import", data={"file": (io.BytesIO(text.encode()), f"{kind}.csv")},
                       content_type="multipart/form-data")


def _confirm(client, kind, text, *, tick=True):
    """What the preview's confirm form posts (its hidden text and file hash), without needing a new row to show it."""
    import hashlib
    data = {"csv_text": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}
    if tick:
        data["confirm"] = "yes"
    _fresh()
    return client.post(f"/settings/data/{kind}/import/confirm", data=data)


def _confirm_from_page(client, kind, text):
    """Press the confirm form exactly as the preview page offers it."""
    _fresh()
    page = _upload(client, kind, text)
    form = lxml_html.fromstring(page.data).xpath("//form[@data-import-confirm]")[0]
    data = {el.get("name"): (el.get("value") if el.tag == "input" else el.text or "") for el in form.xpath(".//input[@type='hidden']|.//textarea")}
    data["confirm"] = "yes"
    _fresh()
    return client.post(urljoin("/", form.get("action")), data=data)


def _statuses(page):
    tree = lxml_html.fromstring(page.data)
    return {int(r.get("data-line")): r.get("data-row-status") for r in tree.xpath("//tr[@data-row-status]")}


def _count(model, org):
    return model.query.filter_by(organization_id=org).count()


def test_customer_import_preview_confirm_retry_and_isolation(co):
    org, office = co["org"], co["office"]
    base = _count(Client, org)
    page = _upload(office, "customers", CUSTOMERS)
    assert page.status_code == 200
    assert _statuses(page) == {2: "NEW", 3: "NEW", 4: "ERROR", 5: "NEW"}
    assert b"Balance" in page.data  # the unused column is named, not silently dropped
    assert _count(Client, org) == base  # preview writes nothing

    refused = _confirm(office, "customers", CUSTOMERS, tick=False)
    assert refused.status_code == 400 and _count(Client, org) == base

    done = _confirm_from_page(office, "customers", CUSTOMERS)
    assert done.status_code == 200 and b"Added 3." in done.data
    assert _count(Client, org) == base + 3
    ada = Client.query.filter_by(organization_id=org, name="Ada Lovelace").one()
    assert ada.postal_code == "K1A 0B1" and ada.province_state == "Ontario"
    assert Client.query.filter(Client.organization_id == org, Client.name.like("=%")).count() == 1

    again = _confirm(office, "customers", CUSTOMERS)  # retry / double press / re-upload
    assert b"Added 0." in again.data and _count(Client, org) == base + 3
    assert set(_statuses(_upload(office, "customers", CUSTOMERS)).values()) == {"EXISTS", "ERROR"}

    other = Client.query.filter(Client.organization_id != org, Client.name == "Ada Lovelace").count()
    assert other == 0  # nothing leaked into any other company


def test_pricebook_import_errors_duplicates_and_changed_file(co):
    org, office = co["org"], co["office"]
    page = _upload(office, "pricebook", PRICEBOOK)
    assert _statuses(page) == {2: "NEW", 3: "NEW", 4: "ERROR", 5: "ERROR", 6: "EXISTS"}
    assert b"Category must be one of" in page.data and b"Unit cost is required" in page.data
    assert CostItem.query.filter_by(organization_id=org, code="IMP-001").count() == 0

    done = _confirm_from_page(office, "pricebook", PRICEBOOK)
    assert b"Added 2." in done.data
    item = CostItem.query.filter_by(organization_id=org, code="IMP-001").one()
    assert (item.unit_cost, item.default_markup_percent, item.supplier, item.is_active) == (M("4.50"), M("20.00"), "Lumber Yard", True)
    assert b"Added 0." in _confirm(office, "pricebook", PRICEBOOK).data
    assert _count(CostItem, org) == 2

    # An existing item is never changed by a later file that carries a different cost.
    changed = PRICEBOOK.replace('"$4.50"', "99")
    assert b"Added 0." in _confirm(office, "pricebook", changed).data
    assert CostItem.query.filter_by(organization_id=org, code="IMP-001").one().unit_cost == M("4.50")

    # The preview's file hash must match what is confirmed.
    with pytest.raises(di.ImportFileError):
        di.apply("pricebook", org, PRICEBOOK, "0" * 64)


def test_bad_files_get_plain_messages(co):
    office = co["office"]
    for body, words in (("", b"empty"), ("a,b\n1,2\n", b"Missing"), ("name\n", b"")):
        r = _upload(office, "customers", body)
        if words:
            assert r.status_code == 400 and words in r.data
    _fresh()
    none = office.post("/settings/data/customers/import", data={}, content_type="multipart/form-data")
    assert none.status_code == 400 and b"Choose a CSV file" in none.data
    _fresh()
    assert office.get("/settings/data/nonsense/import").status_code == 404


def test_roles_field_only_and_other_company_are_kept_apart(co):
    for url in ("/settings/data/", "/settings/data/customers/import", "/settings/data/pricebook/export.csv"):
        _fresh()
        r = co["field"].get(url)
        assert r.status_code in (302, 403) and "/settings/data" not in (r.headers.get("Location") or ""), url
    _fresh()
    r = co["field"].post("/settings/data/customers/import/confirm", data={"confirm": "yes", "csv_text": CUSTOMERS})
    assert r.status_code in (302, 403)
    assert Client.query.filter_by(organization_id=co["org"], name="Ada Lovelace").count() == 0
    _confirm(co["office"], "pricebook", PRICEBOOK)
    # The default company (a different org) sees none of it, in the pricebook or in its export.
    from app.models.cost_item import CostItem as C
    assert C.query.filter(C.organization_id != co["org"], C.code == "IMP-001").count() == 0


def test_imported_item_is_used_on_a_real_quote_screen(co):
    org, office = co["org"], co["office"]
    _confirm(office, "pricebook", PRICEBOOK)
    item = CostItem.query.filter_by(organization_id=org, code="IMP-001").one()
    estimate = create_estimate(project_id=co["project"].id, estimate_number="EST-RB-0099", title="Import check", organization_id=org)
    version = estimate.current_version
    create_section(version, name="Framing")
    db.session.commit()
    url = f"/estimates/{estimate.id}/versions/{version.id}"
    form, data, action = _form(office, url, "/items/new")
    options = {o.get("value"): (o.text or "") for o in form.xpath(".//select[@name='cost_item_id']/option")}
    assert str(item.id) in options and "IMP-001" in options[str(item.id)]
    data.update({"cost_item_id": str(item.id), "quantity": "10", "waste_percent": "0"})
    _fresh()
    assert office.post(action, data=data, follow_redirects=True).status_code == 200
    _fresh()
    page = office.get(url)
    assert b"2x4 stud 8ft" in page.data
    from app.models import EstimateLineItem  # noqa: WPS433
    line = EstimateLineItem.query.filter_by(cost_item_id=item.id).one()
    assert M(str(line.unit_cost)) == M("4.50") and M(str(line.quantity)) == M("10")


def test_scoped_export_round_trips_and_documents_exclusions(co):
    org, office = co["org"], co["office"]
    _confirm(office, "customers", CUSTOMERS)
    _confirm(office, "pricebook", PRICEBOOK)
    db.session.add(CostItem(organization_id=org, code="EVIL-1", name="=SUM(A1)", category="Material", unit="ea",
                            unit_cost=M("1.00"), default_markup_percent=M("0"), is_active=False))
    db.session.commit()
    _fresh()
    out = office.get("/settings/data/pricebook/export.csv")
    assert out.status_code == 200 and out.mimetype == "text/csv"
    text = out.data.decode()
    assert "IMP-001" in text and "'=SUM(A1)" in text and ",no" in text.replace("\r", "")
    _fresh()
    people = office.get("/settings/data/customers/export.csv").data.decode()
    assert "Ada Lovelace" in people and "Hill Family (synthetic)" in people and "'=HYPERLINK" in people
    assert "Harbour" not in people
    # What is exported can be loaded back and everything is then "already there".
    assert set(_statuses(_upload(office, "pricebook", text)).values()) <= {"EXISTS", "ERROR"}
    _fresh()
    index = lxml_html.fromstring(office.get("/settings/data/").data)
    notes = " ".join(index.xpath("//*[@data-export-exclusions]//li/text()"))
    assert "Employee pay" in notes and "Sign-in accounts" in notes and "Other companies" in notes


def test_archive_zip_manifest_matches_its_files_and_stays_in_company(co):
    import hashlib, json, zipfile
    office = co["office"]
    _confirm(office, "customers", CUSTOMERS)
    _confirm(office, "pricebook", PRICEBOOK)
    _fresh()
    index = lxml_html.fromstring(office.get("/settings/data/").data)
    href = index.xpath("//a[@data-archive-link]/@href")[0]
    _fresh()
    r = office.get(href)
    assert r.status_code == 200 and r.mimetype == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.data))
    manifest = json.loads(z.read("manifest.json"))
    assert sorted(z.namelist()) == ["customers.csv", "estimates.csv", "manifest.json", "pricebook.csv", "projects.csv"]
    assert manifest["organization_id"] == co["org"] and manifest["excluded"]
    for entry in manifest["files"]:
        body = z.read(entry["name"])
        assert hashlib.sha256(body).hexdigest() == entry["sha256"] and len(body) == entry["bytes"]
    rows = {e["name"]: e["rows"] for e in manifest["files"]}
    assert rows["pricebook.csv"] == 2 and rows["customers.csv"] == 4  # 3 imported + the Hill Family already there
    _fresh()
    r = co["field"].get(href)
    assert r.status_code in (302, 403) and "zip" not in (r.mimetype or "")


def test_simultaneous_imports_of_overlapping_files_make_each_row_once(co, monkeypatch):
    """Two people press Add on overlapping files at the same moment: the second one's preview is stale (it did not see the
    first one's rows). The save must not crash and must not double anything."""
    org = co["org"]
    first = di.preview("pricebook", org, PRICEBOOK)
    stale = di.preview("pricebook", org, PRICEBOOK)          # both previews taken before either saved
    assert di.apply("pricebook", org, PRICEBOOK, first.sha256)["created"] == 2
    real, calls = di.preview, {"n": 0}

    def stale_once(*a, **k):
        calls["n"] += 1
        return stale if calls["n"] == 1 else real(*a, **k)
    monkeypatch.setattr(di, "preview", stale_once)
    outcome = di.apply("pricebook", org, PRICEBOOK, stale.sha256)  # sees "new" rows that now exist: clash, retry, nothing added
    assert outcome["created"] == 0 and calls["n"] >= 2
    assert _count(CostItem, org) == 2
    # the same for two different files that share one code: the shared one exists once, each file's own rows are added
    other = "code,name,category,unit,unit_cost\nIMP-001,Dup,Material,ea,1\nIMP-777,Own,Material,ea,2\n"
    assert di.apply("pricebook", org, other, di.preview("pricebook", org, other).sha256)["created"] == 1
    assert _count(CostItem, org) == 3
    assert CostItem.query.filter_by(organization_id=org, code="IMP-001").one().name == "2x4 stud 8ft"


def test_project_and_estimate_lists_are_scoped_read_only_and_leave_out_pricing_settings(co):
    from app.models import Project
    from app.models.user import User  # noqa: F401
    org, office = co["org"], co["office"]
    from app.services import create_estimate
    create_estimate(project_id=co["project"].id, estimate_number="EST-RB-0042", title="Deck", organization_id=org)
    db.session.commit()
    _fresh()
    projects = office.get("/settings/data/projects/export.csv").data.decode()
    estimates = office.get("/settings/data/estimates/export.csv").data.decode()
    assert "Hill Addition (synthetic)" in projects and "Hill Family (synthetic)" in projects
    assert "EST-RB-0042" in estimates and "Deck" in estimates
    header = estimates.splitlines()[0].lower()
    for left_out in ("overhead", "profit", "margin", "labour", "rate"):
        assert left_out not in header
    from app.models import Organization
    other_org = Organization.query.filter(Organization.id != org).first().id
    stranger = Client(name="Stranger", organization_id=other_org)
    db.session.add(stranger)
    db.session.flush()
    db.session.add(Project(name="Other Company Secret Job", organization_id=other_org, status="Active", client_id=stranger.id))
    db.session.commit()
    _fresh()
    assert "Other Company Secret Job" not in office.get("/settings/data/projects/export.csv").data.decode()
    assert "Other Company Secret Job" not in office.get("/settings/data/archive.zip").data.decode("latin-1")
    # read only: there is no way to load them back
    _fresh()
    assert office.get("/settings/data/projects/import").status_code == 404
    _fresh()
    assert office.post("/settings/data/estimates/import/confirm", data={"confirm": "yes", "csv_text": "x", "sha256": "y"}).status_code == 404
    _fresh()
    r = co["field"].get("/settings/data/projects/export.csv")
    assert r.status_code in (302, 403)
    _fresh()
    notes = " ".join(lxml_html.fromstring(office.get("/settings/data/").data).xpath("//*[@data-export-exclusions]//li/text()"))
    assert "cannot be imported back" in notes and "Estimate lines" in notes
