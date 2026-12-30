"""PRO Desk walk-in, Quick Quote and standard building: a form sent twice is one record (Codex train321-326). Synthetic only."""
from __future__ import annotations

import re

from app.models.supplier_quote import SupplierBuildingAssembly, SupplierCustomer, SupplierQuote
from tests.test_supplier_pro_desk import QUICK, _ready_supplier, _standard, _start  # noqa: F401
from tests.test_supplier_pro_desk import app, client  # noqa: F401

WALK_IN = {"customer_name": "Synthetic Farmer", "customer_phone": "613-555-0100", "demo_synthetic": "yes"}


def _token(store, path):
    return re.search(r'name="form_token" value="([^"]+)"', store.get(path).data.decode()).group(1)


def test_walk_in_retry_with_the_same_page_is_one_draft_and_one_customer(app, client):
    supplier, store = _ready_supplier(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/new"
    token = _token(store, path)
    quotes, customers = SupplierQuote.query.count(), SupplierCustomer.query.count()
    first = store.post(path, data={**WALK_IN, "form_token": token})
    again = store.post(path, data={**WALK_IN, "form_token": token})  # the reply was lost: the same POST is sent again
    assert first.status_code == again.status_code == 302 and first.headers["Location"] == again.headers["Location"]
    assert SupplierQuote.query.count() == quotes + 1 and SupplierCustomer.query.count() == customers + 1


def test_a_page_opened_again_is_a_new_walk_in_even_if_it_looks_the_same(app, client):
    supplier, store = _ready_supplier(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/new"
    a, b = _token(store, path), _token(store, path)
    assert a != b
    quotes = SupplierQuote.query.count()
    store.post(path, data={**WALK_IN, "form_token": a})
    store.post(path, data={**WALK_IN, "form_token": b})
    assert SupplierQuote.query.count() == quotes + 2


def test_a_wrong_form_corrected_with_the_same_page_still_saves_once(app, client):
    supplier, store = _ready_supplier(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/new"
    token = _token(store, path)
    quotes = SupplierQuote.query.count()
    bad = store.post(path, data={**WALK_IN, "customer_name": "", "form_token": token})
    assert bad.status_code == 400 and token in bad.data.decode() and SupplierQuote.query.count() == quotes
    assert store.post(path, data={**WALK_IN, "form_token": token}).status_code == 302
    assert SupplierQuote.query.count() == quotes + 1


def test_a_changed_retry_is_not_dropped_and_comes_back_with_a_fresh_form(app, client):
    supplier, store = _ready_supplier(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/new"
    token = _token(store, path)
    store.post(path, data={**WALK_IN, "form_token": token})
    quotes = SupplierQuote.query.count()
    changed = store.post(path, data={**WALK_IN, "customer_name": "Second Synthetic Farmer", "form_token": token})
    page = changed.data.decode()
    assert changed.status_code == 400 and "already saved" in page and "Second Synthetic Farmer" in page
    assert SupplierQuote.query.count() == quotes
    fresh = re.search(r'name="form_token" value="([^"]+)"', page).group(1)
    assert fresh != token
    assert store.post(path, data={**WALK_IN, "customer_name": "Second Synthetic Farmer", "form_token": fresh}).status_code == 302
    assert SupplierQuote.query.count() == quotes + 1


def test_quick_quote_retry_is_one_quote_one_customer_one_sketch(app, client):
    import io

    supplier, store = _ready_supplier(app, client)
    assert _standard(store, supplier).status_code == 302
    standard = SupplierBuildingAssembly.query.filter_by(supplier_id=supplier.id).one()
    path = f"/supplier/{supplier.id}/pro-desk/quick"
    page = store.get(path).data.decode()
    token = re.search(r'name="form_token" value="([^"]+)"', page).group(1)
    started = re.search(r'name="started_at" value="([^"]+)"', page).group(1)
    from PIL import Image

    image = io.BytesIO()
    Image.new("RGB", (2, 2), "white").save(image, format="PNG")
    png = image.getvalue()

    def send():
        return store.post(path, data={"customer_name": "Synthetic Farmer", "demo_synthetic": "yes", "assembly_id": str(standard.id),
                                      "started_at": started, "form_token": token, **QUICK,
                                      "sketch": (io.BytesIO(png), "sketch.png")}, content_type="multipart/form-data")

    quotes, customers = SupplierQuote.query.count(), SupplierCustomer.query.count()
    one, two = send(), send()
    assert one.status_code == two.status_code == 302 and one.headers["Location"] == two.headers["Location"]
    assert SupplierQuote.query.count() == quotes + 1 and SupplierCustomer.query.count() == customers + 1
    from app.services import supplier_pro_desk as P

    quote = SupplierQuote.query.order_by(SupplierQuote.id.desc()).first()
    assert quote.spec_json["quick"] and len(P.active_sketches(quote)) == 1


def test_standard_building_retry_is_one_standard_and_changed_retry_is_refused(app, client):
    supplier, store = _ready_supplier(app, client)
    page = store.get(f"/supplier/{supplier.id}/pro-desk/standards").data.decode()
    token = re.search(r'name="form_token" value="([^"]+)"', page).group(1)
    one = _standard(store, supplier, form_token=token)
    two = _standard(store, supplier, form_token=token)
    assert one.status_code == two.status_code == 302
    assert SupplierBuildingAssembly.query.filter_by(supplier_id=supplier.id).count() == 1
    changed = _standard(store, supplier, form_token=token, name="A different standard (synthetic)")
    assert changed.status_code == 400 and b"already saved" in changed.data and b"A different standard (synthetic)" in changed.data
    assert SupplierBuildingAssembly.query.filter_by(supplier_id=supplier.id).count() == 1
    stored = SupplierBuildingAssembly.query.filter_by(supplier_id=supplier.id).one()
    quick_page = store.get(f"/supplier/{supplier.id}/pro-desk/quick").data.decode()
    assert "_form" not in quick_page and stored.values_json["_form"]["token"] == token


def test_retry_protection_holds_after_more_than_300_later_saves(app, client):
    """Codex train345/346: the original submission is recognised however many records were saved after it (no history scan)."""
    from app.models.supplier_quote import SupplierPriceImport
    from app.models.user import User
    from app.services import supplier_pro_desk as P
    from tests.test_supplier_pro_desk import STANDARD

    supplier, store = _ready_supplier(app, client)
    user = next(u for u in User.query.all() if u.display_name)
    first = {"customer_name": "Original Farmer", "form_token": "tok-original"}
    original = P.start_quote(supplier, first, user=user, demo_synthetic=True)
    for n in range(305):
        P.start_quote(supplier, {"customer_name": f"Later {n}", "form_token": f"tok-{n}"}, user=user, demo_synthetic=True)
    quotes, customers = SupplierQuote.query.count(), SupplierCustomer.query.count()
    again = P.start_quote(supplier, first, user=user, demo_synthetic=True)
    assert again.id == original.id and SupplierQuote.query.count() == quotes and SupplierCustomer.query.count() == customers
    with __import__("pytest").raises(P.ReusedFormError):
        P.start_quote(supplier, {**first, "customer_name": "Changed"}, user=user, demo_synthetic=True)
    # a fresh token with the same answers is still a new, intentional save
    P.start_quote(supplier, {**first, "form_token": "tok-fresh"}, user=user, demo_synthetic=True)
    assert SupplierQuote.query.count() == quotes + 1

    form = {"name": "Standard original (synthetic)", "basis": "Synthetic", "form_token": "std-original", **STANDARD}
    row, errors = P.save_assembly(supplier, form, user=user, demo_synthetic=True)
    assert row is not None, errors
    for n in range(305):
        P.save_assembly(supplier, {**form, "name": f"Standard {n}", "form_token": f"std-{n}"}, user=user, demo_synthetic=True)
    count = SupplierBuildingAssembly.query.filter_by(supplier_id=supplier.id).count()
    same, _e = P.save_assembly(supplier, form, user=user, demo_synthetic=True)
    assert same.id == row.id and SupplierBuildingAssembly.query.filter_by(supplier_id=supplier.id).count() == count

    def csv(sku):
        return (f"sku,description,unit,price,effective_from\n{sku},Item (synthetic),EA,1.00,2026-01-01\n").encode()

    kw = dict(authorized_by="Synthetic manager", user=user, demo_synthetic=True)
    one = P.import_price_file(supplier, filename="a.csv", content=csv("S-0"), form_token="csv-original", **kw)
    for n in range(1, 306):
        P.import_price_file(supplier, filename="a.csv", content=csv(f"S-{n}"), form_token=f"csv-{n}", **kw)
    imports = SupplierPriceImport.query.filter_by(supplier_id=supplier.id).count()
    assert P.import_price_file(supplier, filename="a.csv", content=csv("S-0"), form_token="csv-original", **kw).id == one.id
    assert SupplierPriceImport.query.filter_by(supplier_id=supplier.id).count() == imports
