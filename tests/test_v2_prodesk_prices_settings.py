"""PRO Desk price file and quote settings: a delayed copy of an older submission never rewrites newer work (Codex train341-344).
Synthetic only."""
from __future__ import annotations

import io
import re

from app.models.supplier_quote import SupplierPriceImport, SupplierQuoteSettings, SupplierSellingPrice
from app.models.supplier_catalogue import SupplierProduct
from tests.test_supplier_pro_desk import _sign_in
from tests.test_supplier_pro_desk import app, client  # noqa: F401

HEAD = "sku,description,unit,pack_qty,price,discount_percent,discount_rule,effective_from,effective_to,availability,store\n"


def _csv(price, sku="SYN-342", day="2026-01-01"):
    return f"{HEAD}{sku},2x4x16 SPF (synthetic),EA,,{price},,,{day},,IN_STOCK,\n"


def _token(store, path):
    return re.search(r'name="form_token" value="([^"]+)"', store.get(path).data.decode()).group(1)


def _upload(store, path, csv, token, who="Synthetic manager"):
    return store.post(path, data={"authorized_by": who, "demo_synthetic": "yes", "form_token": token,
                                  "price_file": (io.BytesIO(csv.encode()), "prices.csv")}, content_type="multipart/form-data")


def _current(supplier_id, sku="SYN-342"):
    product = SupplierProduct.query.filter_by(supplier_id=supplier_id, sku=sku).one()
    rows = SupplierSellingPrice.query.filter_by(supplier_product_id=product.id).order_by(SupplierSellingPrice.id).all()
    return product, rows


def test_a_delayed_copy_of_the_first_file_never_restores_the_old_price(app, client):
    supplier, store = _sign_in(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/prices"
    first_token, second_token = _token(store, path), _token(store, path)
    _upload(store, path, _csv("62.00"), first_token)
    _upload(store, path, _csv("68.00", day="2026-01-02"), second_token)
    imports = SupplierPriceImport.query.filter_by(supplier_id=supplier.id).count()
    delayed = _upload(store, path, _csv("62.00"), first_token)  # the original request arrives again, late
    assert delayed.status_code == 302
    assert SupplierPriceImport.query.filter_by(supplier_id=supplier.id).count() == imports == 2
    _product, rows = _current(supplier.id)
    assert [str(r.amount) for r in rows] == ["62.0000", "68.0000"]


def test_a_fresh_page_reloading_the_same_62_file_is_a_new_import(app, client):
    supplier, store = _sign_in(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/prices"
    _upload(store, path, _csv("62.00"), _token(store, path))
    _upload(store, path, _csv("68.00", day="2026-01-02"), _token(store, path))
    _upload(store, path, _csv("62.00", day="2026-01-03"), _token(store, path))  # intentional: a new page, a new file
    _p, rows = _current(supplier.id)
    assert [str(r.amount) for r in rows] == ["62.0000", "68.0000", "62.0000"]
    _upload(store, path, _csv("62.00", day="2026-01-03"), _token(store, path))  # the same file again, by choice on a fresh page
    assert SupplierPriceImport.query.filter_by(supplier_id=supplier.id).count() == 4


def test_the_same_page_with_a_different_file_is_refused_and_a_bad_file_can_be_corrected(app, client):
    supplier, store = _sign_in(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/prices"
    token = _token(store, path)
    bad = _upload(store, path, "sku,price\nA,1\n", token)  # malformed: no import, the page's token is still unused
    assert bad.status_code == 302 and SupplierPriceImport.query.filter_by(supplier_id=supplier.id).count() == 0
    _upload(store, path, _csv("62.00"), token)
    assert SupplierPriceImport.query.filter_by(supplier_id=supplier.id).count() == 1
    other = _upload(store, path, _csv("99.00"), token)
    page = store.get(path).data.decode()
    assert other.status_code == 302 and SupplierPriceImport.query.filter_by(supplier_id=supplier.id).count() == 1
    _p, rows = _current(supplier.id)
    assert [str(r.amount) for r in rows] == ["62.0000"] and "99.00" not in page


def test_a_mixed_file_keeps_its_rejected_rows_and_hides_the_form_mark(app, client):
    supplier, store = _sign_in(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/prices"
    mixed = _csv("62.00") + "SYN-BAD,Bad row (synthetic),EA,,not-a-number,,,2026-01-01,,IN_STOCK,\n"
    token = _token(store, path)
    _upload(store, path, mixed, token)
    _upload(store, path, mixed, token)
    record = SupplierPriceImport.query.filter_by(supplier_id=supplier.id).one()
    assert (record.rows_loaded, record.rows_rejected) == (1, 1)
    page = store.get(path).data.decode()
    assert "price is not a number" in page and "form_token" not in page.split("data-price-import")[1]


def test_an_older_settings_tab_cannot_put_old_tax_and_delivery_back(app, client):
    supplier, store = _sign_in(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/settings"

    def version():
        return re.search(r'name="seen_version" value="([^"]*)"', store.get(path).data.decode()).group(1)

    def save(**data):
        base = {"tax_label": "HST", "tax_rate_percent": "13", "validity_days": "30", "default_delivery_charge": "150",
                "terms_text": "Synthetic terms.", "seen_version": version()}
        return store.post(path, data={**base, **data}, follow_redirects=True)

    save()
    old_tab = version()                         # tab A opens
    save(tax_rate_percent="15", default_delivery_charge="170")  # tab B saves the newer tax and delivery
    stale = store.post(path, data={"tax_label": "HST", "tax_rate_percent": "13", "validity_days": "30",
                                   "default_delivery_charge": "150", "terms_text": "Only the terms changed",
                                   "seen_version": old_tab}, follow_redirects=True)
    row = SupplierQuoteSettings.query.filter_by(supplier_id=supplier.id).one()
    assert str(row.tax_rate_percent) == "15.000" and str(row.default_delivery_charge) == "170.00"
    assert row.terms_text == "Synthetic terms." and b"changed since you opened this page" in stale.data
    save(terms_text="Fresh terms", tax_rate_percent="15", default_delivery_charge="170")              # a fresh page's correction is kept
    row = SupplierQuoteSettings.query.filter_by(supplier_id=supplier.id).one()
    assert row.terms_text == "Fresh terms" and str(row.tax_rate_percent) == "15.000"
    missing = store.post(path, data={"tax_label": "HST", "tax_rate_percent": "1", "validity_days": "30"}, follow_redirects=True)
    assert b"changed since you opened this page" in missing.data
    assert str(SupplierQuoteSettings.query.filter_by(supplier_id=supplier.id).one().tax_rate_percent) == "15.000"


def test_retry_after_invalid_file_requires_explicit_price_type_in_browser(app, client):
    supplier, store = _sign_in(app, client)
    path = f"/supplier/{supplier.id}/pro-desk/prices"
    bad = _upload(store, path, "sku,price\nA,1\n", _token(store, path))
    html = store.get(bad.location).data
    assert b'name="demo_synthetic" value="yes" required' in html
    assert b'name="demo_synthetic" value="no" required' in html
    assert b'Synthetic manager' not in html
    assert b'Which prices' not in store.get(path).data
