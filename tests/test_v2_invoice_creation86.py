"""A form opened before a void must not silently recreate the cancelled invoice."""
import pytest
from decimal import Decimal

from app.models.service_job import ServiceJobInvoice
from tests.service_forms import served_fields, submit
from tests.test_accounting_quickbooks import app, people, job  # noqa: F401
from tests.test_v2_payment_reversal_reentry import _client, _service_invoice


@pytest.mark.no_office_auth
def test_reissue_requires_form_from_after_void(app, people, job):
    order_id, inv_id, _ = _service_invoice(people["ben"])
    c = _client(app)
    path = f"/service/{order_id}/invoice"
    submit(c, path + "/void", data={"reason": "Correct tax"})
    first = ServiceJobInvoice.query.filter_by(id=inv_id).one()
    assert first.status == "VOID"
    fresh = served_fields(c, path)
    assert fresh["basis"] == str(inv_id)
    for stale in ({}, {"basis": "0"}):
        response = c.post(path, data={**stale, "tax_percent": "13"}, follow_redirects=True)
        assert b"Reload the call" in response.data
        assert ServiceJobInvoice.query.filter_by(work_order_id=order_id).count() == 1
    c.post(path, data={**fresh, "tax_percent": "10"})
    replacement = ServiceJobInvoice.query.filter_by(work_order_id=order_id, status="SENT").one()
    assert replacement.tax_percent == Decimal("10")
    assert first.status == "VOID"
