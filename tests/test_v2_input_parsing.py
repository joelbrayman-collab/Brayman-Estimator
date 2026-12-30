"""Quantities and money on the Field delivery and material forms, the Office early-exception form, QuickBooks reconciliation and
receipt review are read exactly one way (exact Decimal, finite bounds). A refused press changes nothing and a corrected press
works; a double press is one record; a re-used confirmation id with different content is refused. Synthetic, in-memory."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal as D

import pytest

from app import db
from app.models import DeliveryConfirmation, FieldMaterialRequest
from app.services import accounting as A
from app.services import field_operations as FO
from app.services import procurement_gate as G
from app.services.local_time import local_today
from tests.test_magnificent_seven import ORG, Person, env  # noqa: F401

pytestmark = pytest.mark.no_office_auth

BAD_QTY = ["1e1", "1,5", "12.0005", "٣", "1_0", "NaN", "Infinity", "-1", "1000001", "9" * 30, "1 2", "$5", "1.2.3", "0x10"]
BAD_MONEY = ["1e3", "1,5", "12.505", "٣", "1_000", "NaN", "-5", "9" * 20, "1.2.3", "ten", "1,00"]


def _url(facts, tail):
    return f"/field/projects/{facts['project'].id}/{tail}"


def test_delivery_form_refuses_bad_quantities_with_no_write_then_the_corrected_press_records_once(env):
    app, facts = env
    kevin, url = Person(app, "kevin"), _url(facts, f"deliveries/{facts['order'].id}")
    base = {"outcome": "SHORT", "received_1": "30", "received_2": "60", "note": "10 boards missing"}
    for bad in BAD_QTY:
        for field in ("received_1", "damaged_2"):
            kevin.flash_after(url, {**base, field: bad})
            assert DeliveryConfirmation.query.count() == 0, (field, bad)
    for extra in ({"received_9": "1"}, {"damaged_9": "1"}):
        kevin.flash_after(url, {**base, **extra})
        assert DeliveryConfirmation.query.count() == 0
    kevin.flash_after(url, {**base, "client_uuid": "not-a-uuid"})                 # no longer silently non-idempotent
    assert DeliveryConfirmation.query.count() == 0
    # a repeated field in one press
    from werkzeug.datastructures import MultiDict
    kevin.flash_after(url, MultiDict(list(base.items()) + [("received_1", "99")]))
    assert DeliveryConfirmation.query.count() == 0
    token = str(uuid.uuid4())
    kevin.flash_after(url, {**base, "client_uuid": token})
    kevin.flash_after(url, {**base, "client_uuid": token})                         # double press
    assert DeliveryConfirmation.query.count() == 1
    row = DeliveryConfirmation.query.one()
    assert [(l["number"], D(l["received"])) for l in row.lines_json] == [(1, D("30")), (2, D("60"))]
    # the same id with other quantities is refused and changes nothing
    msg = kevin.flash_after(url, {**base, "received_1": "31", "client_uuid": token})
    assert "different delivery" in msg and DeliveryConfirmation.query.count() == 1


def test_material_request_form_refuses_bad_quantities_and_ids_with_no_write_then_the_corrected_press_works(env):
    app, facts = env
    kevin, url = Person(app, "kevin"), _url(facts, "materials")
    base = {"description": "Screws", "quantity": "3", "unit": "PKG"}
    for bad in BAD_QTY + ["0", "0.0004", ""]:
        kevin.flash_after(url, {**base, "quantity": bad})
        assert FieldMaterialRequest.query.count() == 0, bad
    for bad in ("abc", "9" * 40, "1e1", "-1", "٣"):
        kevin.flash_after(url, {**base, "canonical_material_id": bad})
        assert FieldMaterialRequest.query.count() == 0, bad
    kevin.flash_after(url, {**base, "client_request_uuid": "nope"})
    assert FieldMaterialRequest.query.count() == 0
    kevin.flash_after(url, {**base, "quantity": "1,500.250"})
    row = FieldMaterialRequest.query.one()
    assert row.quantity == D("1500.250")


@pytest.mark.parametrize("raw,expected", [("1,500.00", "1500.00"), ("$2,500", "2500.00"), ("0", "0.00"), ("12.50", "12.50"),
                                          ("999,999,999,999.99", "999999999999.99")])
def test_money_valid_forms_are_kept(raw, expected):
    assert G._amount(raw, "amount") == D(expected) and FO.parse_money(raw, "Amount") == D(expected)


def test_early_exception_form_refuses_bad_exposure_with_no_write_then_the_corrected_press_works(env):
    app, facts = env
    from app.models.procurement_governance import EarlyProcurementException

    ben = Person(app, "ben")
    url = f"/projects/{facts['project'].id}/supplier-requests/{facts['share'].id}/early-exception"
    base = {"reason": "Long lead windows", "proposed_commitment": "Windows", "approving_authority": "Joel, owner"}
    for bad in BAD_MONEY + [""]:
        ben.flash_after(url, {**base, "financial_exposure": bad})
        assert EarlyProcurementException.query.count() == 0, bad
    ben.flash_after(url, {**base, "financial_exposure": "2,500.00"})
    assert EarlyProcurementException.query.one().financial_exposure == D("2500.00")


def test_parsers_read_one_way_and_never_overflow():
    for bad in BAD_MONEY:
        with pytest.raises(G.ProcurementGateError):
            G._amount(bad, "amount")
        with pytest.raises(FO.FieldOperationError):
            FO.parse_money(bad, "Amount")
    for bad in BAD_QTY + ["0"]:
        with pytest.raises(FO.FieldOperationError):
            FO.parse_quantity(bad)


def test_quickbooks_amounts_read_credits_and_refuse_a_guess():
    assert A._decimal('"3,988.23"'.strip('"')) == D("3988.23")
    assert A._decimal("(12.00)") == D("-12.00") and A._decimal("-12.00") == D("-12.00") and A._decimal("CA$1,250.50") == D("1250.50")
    assert A._decimal("0.00") == D("0.00")
    for bad in ("1,5", "12,50", "1e3", "٣", "9" * 20, "12.505", "NaN", "", "abc", "1.2.3"):
        assert A._decimal(bad) is None, bad
    assert A._parse_hours("7:30") == D("7.50") and A._parse_hours("7.5") == D("7.50") and A._parse_hours("0") == D("0.00")
    for bad in ("-1:-30", "99999999:5", "1:75", "1e2", "2:30:10", "25000", "-3", "٣:30", ":", "abc"):
        assert A._parse_hours(bad) is None, bad


def test_reconcile_never_reads_a_decimal_comma_as_thousands(env):
    app, facts = env

    report = ("Invoice List\n\nDate,Transaction type,Num,Customer,Due date,Amount,Open balance\n"
              "21/10/2026,Invoice,1043,Someone,20/11/2026,\"1,5\",0.00\n"
              f"21/10/2026,Invoice,1044,Someone,20/11/2026,{'9' * 30},0.00\n").encode()
    result = A.reconcile(ORG, filename="x.csv", content=report, user=facts["ben"])
    amounts = {u["number"]: u["amount"] for u in result["unknown_in_calibraytai"]}
    assert amounts == {"1043": "None", "1044": "None"}            # unreadable is shown as unreadable, never 15.00 or a crash



def test_truncated_numbered_invoice_prevents_partial_import(env):
    app, facts = env
    report = b"Num,Amount,Open Balance\nINV-FAKE,100,100\nINV-SHORT\n"
    with pytest.raises(A.AccountingError, match="row 3"):
        A.reconcile(ORG, filename="check.csv", content=report, user=facts["ben"])
    assert A.last_reconciliation(ORG) is None
