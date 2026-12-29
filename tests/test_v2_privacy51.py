"""V2-006 privacy and replay: the Field print PDF, the customer quote link (bearer link, expired, replaced, tampered), and a
payment id replayed after a correction. Synthetic only; existing fixtures; positive controls on every denial."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import io
import re
from datetime import datetime, timedelta

import pytest

from tests.test_v2_field_week_from_seed import PHONE, _ok, _tech_id, week  # noqa: F401
from tests.test_change_order_review_workflow import app, client  # noqa: F401,E402
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401,E402

MONEY = ("wage", "hourly", "unit cost", "unit_cost", "margin", "loaded", "profit", "labour cost")


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    return " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages).lower()


def _page_text(data: bytes) -> str:
    body = re.sub(r"(?is)<(style|script)\b.*?</\1>", " ", data.decode("utf-8", "replace"))
    return re.sub(r"<[^>]+>", " ", body).lower()


def test_field_print_pdf_and_the_customer_quote_link_carry_no_internal_money_and_obey_their_bearer_rules(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.quick_quote import QuickQuote, QuickQuoteLink

    # Field print PDF: a real PDF for the technician, with the day's work and no wage or cost words.
    r = tech.get("/field/today/print.pdf", headers=PHONE)
    assert r.status_code == 200 and r.data[:5] == b"%PDF-"
    text = _pdf_text(r.data)
    assert text.strip() and not [w for w in MONEY if w in text] and "$" not in text
    assert office.get("/field/today/print.pdf").status_code in (200, 302, 403, 404)  # office is not the audience; never an error page
    assert public.get("/field/today/print.pdf").status_code in (302, 401, 403)

    qid = QuickQuote.query.filter_by(number=out["quote"]).one().id
    cred = out["link"].rsplit("/service-quote/", 1)[1]
    lookup, _, secret = cred.partition(".")
    # Positive control: the real link shows the quote and its PDF, with the price the customer is shown and nothing internal.
    page = public.get(f"/service-quote/{cred}", headers=PHONE)
    assert page.status_code == 200 and "450.00" in _page_text(page.data)
    assert not [w for w in MONEY if w in _page_text(page.data)]
    pdf = public.get(f"/service-quote/{cred}/quotation.pdf")
    assert pdf.status_code == 200 and "450.00" in _pdf_text(pdf.data) and not [w for w in MONEY if w in _pdf_text(pdf.data)]
    # The secret and the lookup are both needed; a guess or a swap shows nothing about the quote.
    for bad in (f"{lookup}.{secret[:-1]}x", f"{lookup}.", f".{secret}", f"{lookup}x.{secret}", secret, "a.b", f"{lookup}.{secret}.x"):
        for suffix in ("", "/quotation.pdf"):
            g = public.get(f"/service-quote/{bad}{suffix}")
            assert g.status_code in (404, 410), (bad, suffix, g.status_code)
            assert b"Synthetic Dental" not in g.data and b"450.00" not in g.data
        a = public.post(f"/service-quote/{bad}/answer", data={"answer": "accept", "agree": "yes", "customer_name": "X"})
        assert a.status_code in (404, 410)
    db.session.expire_all()
    assert QuickQuote.query.get(qid).status == "SENT"
    # Expired: past its date the link is gone for view, PDF and answer, and nothing is recorded.
    link = QuickQuoteLink.query.filter_by(lookup_key=lookup).one()
    link.expires_at = datetime.utcnow() - timedelta(minutes=1)
    db.session.commit()
    for u in (f"/service-quote/{cred}", f"/service-quote/{cred}/quotation.pdf"):
        assert public.get(u).status_code == 410
    assert public.post(f"/service-quote/{cred}/answer", data={"answer": "accept", "agree": "yes", "customer_name": "Dr. S"}).status_code == 410
    db.session.expire_all()
    assert QuickQuote.query.get(qid).status == "SENT"
    # Replaced: sending again makes a new link, the old one stays dead, and the new one works.
    link.expires_at = datetime.utcnow() + timedelta(days=5)
    db.session.commit()
    from app.services import quick_quotes as qq
    from tests.auth_fixtures import ensure_office_user  # noqa: F401
    from app.models.user import User
    office_user = User.query.filter_by(email=seed.OFFICE[0]).one()
    new = qq.create_link("ORG-001" if False else QuickQuote.query.get(qid).organization_id, qid, user=office_user)
    assert public.get(f"/service-quote/{cred}").status_code == 410
    assert public.post(f"/service-quote/{cred}/answer", data={"answer": "accept", "agree": "yes", "customer_name": "Dr. S"}).status_code == 410
    assert public.get(f"/service-quote/{new}").status_code == 200
    db.session.expire_all()
    assert QuickQuote.query.get(qid).status == "SENT"
    # Answered once through the new link; the same answer again changes nothing and the old link stays dead.
    ans = {"answer": "accept", "agree": "yes", "customer_name": "Dr. Synthetic"}
    public.post(f"/service-quote/{new}/answer", data=ans)
    public.post(f"/service-quote/{new}/answer", data=ans)
    db.session.expire_all()
    q = QuickQuote.query.get(qid)
    assert q.status == "ACCEPTED" and q.accepted_by_name == "Dr. Synthetic"


def test_a_payment_id_replayed_after_a_correction_never_posts_again_and_a_changed_retry_is_refused(app):
    from decimal import Decimal as D
    import pytest as _pt
    from app.models.service_job import ServiceJobPayment
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    from tests.test_v2_service_job_end_to_end import ORG, _call, _linked_worker, _owner

    owner = _owner()
    worker = _linked_worker(owner)
    order = _call(owner, worker, mode="FLAT_RATE", flat="100")
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    sj.create_invoice(ORG, order.id, user=owner, tax_percent="0")

    first = sj.record_payment(ORG, order.id, user=owner, amount="40", method="CASH", submission_token="pay-1")
    again = sj.record_payment(ORG, order.id, user=owner, amount="40", method="CASH", submission_token="pay-1")
    assert again.id == first.id and ServiceJobPayment.query.count() == 1
    # The same id with a different amount, method or call is a changed retry: refused, nothing recorded, nothing altered.
    for amount, method in (("60", "CASH"), ("40", "CHEQUE"), ("4O", "CASH")):
        with _pt.raises(sw.ServiceError, match="already used for a different payment"):
            sj.record_payment(ORG, order.id, user=owner, amount=amount, method=method, submission_token="pay-1")
    assert ServiceJobPayment.query.count() == 1 and sj.live_invoice(ORG, order.id).amount_paid == D("40.00")
    # Correct it: reverse, then replay the very same press. The reversed payment is not posted again.
    sj.reverse_payment(ORG, order.id, first.id, user=owner, reason="Wrong amount")
    assert sj.live_invoice(ORG, order.id).amount_paid == D("0.00")
    replay = sj.record_payment(ORG, order.id, user=owner, amount="40", method="CASH", submission_token="pay-1")
    assert replay.id == first.id and replay.status != "RECEIVED"
    assert ServiceJobPayment.query.count() == 1 and sj.live_invoice(ORG, order.id).amount_paid == D("0.00")
    # The corrected payment is a new press with a new id and posts once.
    good = sj.record_payment(ORG, order.id, user=owner, amount="60", method="CASH", submission_token="pay-2")
    sj.record_payment(ORG, order.id, user=owner, amount="60", method="CASH", submission_token="pay-2")
    assert good.id != first.id and ServiceJobPayment.query.count() == 2
    assert sj.live_invoice(ORG, order.id).amount_paid == D("60.00")
    with _pt.raises(sw.ServiceError):
        sj.reverse_payment(ORG, order.id, first.id, user=owner, reason="again")
    assert sj.live_invoice(ORG, order.id).amount_paid == D("60.00")
