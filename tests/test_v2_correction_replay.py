"""V2-006 F product test: a correction note pressed twice is one line in the invoice history. Synthetic."""
from __future__ import annotations

from app import db
from tests.test_v2_field_week_from_seed import week  # noqa: F401


def _gc_invoice(week):
    from app.models.accounting import CustomerInvoice
    seed, out, app, office, tech, public = week
    office.post(f"/accounting/projects/{out['gc_project_id']}/invoices/new",
                data={"proposal_id": str(out["gc_proposal_id"]), "kind": "DEPOSIT", "percent": "30", "amount": "", "change_order_id": "", "description": ""})
    db.session.expire_all()
    return CustomerInvoice.query.filter_by(project_id=out["gc_project_id"]).order_by(CustomerInvoice.id.desc()).first().id


def _entries(number):
    from app.models.accounting import AccountingEvent
    db.session.expire_all()
    return [e.note for e in AccountingEvent.query.filter_by(record_key=number, subject="invoice", kind="CORRECTION").order_by(AccountingEvent.id)]


def _form(office, iid):
    from lxml import html as lxml_html
    page = lxml_html.fromstring(office.get(f"/accounting/invoices/{iid}").data)
    form = page.xpath("//form[contains(@action,'/correction')]")[0]
    return form.get("action"), {i.get("name"): i.get("value") or "" for i in form.xpath(".//input[@type='hidden']")}


def test_f_a_lost_response_retry_and_a_double_press_of_one_rendered_form_record_one_entry(week):
    from app.models.accounting import CustomerInvoice
    iid = _gc_invoice(week)
    number = db.session.get(CustomerInvoice, iid).number
    office = week[3]
    action, hidden = _form(office, iid)
    assert hidden.get("form_token")
    for _ in range(2):
        office.post(action, data={**hidden, "note": "Fixed the HST line in QuickBooks"})
    assert _entries(number) == ["Fixed the HST line in QuickBooks"]


def test_f_deliberate_identical_notes_from_fresh_forms_are_two_entries(week):
    from app.models.accounting import CustomerInvoice
    iid = _gc_invoice(week)
    number = db.session.get(CustomerInvoice, iid).number
    office = week[3]
    for _ in range(2):
        action, hidden = _form(office, iid)  # a fresh page each time
        office.post(action, data={**hidden, "note": "Fixed the HST line in QuickBooks"})
    assert _entries(number) == ["Fixed the HST line in QuickBooks"] * 2


def test_f_a_used_form_with_a_changed_note_is_refused_and_nothing_is_added(week):
    from app.models.accounting import CustomerInvoice
    iid = _gc_invoice(week)
    number = db.session.get(CustomerInvoice, iid).number
    office = week[3]
    action, hidden = _form(office, iid)
    office.post(action, data={**hidden, "note": "Fixed the HST line in QuickBooks"})
    r = office.post(action, data={**hidden, "note": "Something else entirely"}, follow_redirects=True)
    assert b"already used for a different correction" in r.data
    assert _entries(number) == ["Fixed the HST line in QuickBooks"]


def test_f_four_sessions_pressing_one_form_at_once_record_one_entry(week):
    from app.models.accounting import CustomerInvoice
    from tests.test_v2_quote_customer_answer import _race
    iid = _gc_invoice(week)
    number = db.session.get(CustomerInvoice, iid).number
    seed, out, app, office, tech, public = week
    action, hidden = _form(office, iid)
    from tests.test_v2_field_week_from_seed import _login
    clients = []
    for _ in range(4):
        c = app.test_client()
        _login(c, app, seed.OFFICE[0])
        clients.append(c)
    _race([lambda c=c: c.post(action, data={**hidden, "note": "Fixed the HST line in QuickBooks"}) for c in clients])
    assert _entries(number) == ["Fixed the HST line in QuickBooks"]


def test_f_an_invoices_own_history_still_shows_its_correction_after_more_than_500_other_events(week):
    from app.models.accounting import AccountingEvent, CustomerInvoice
    iid = _gc_invoice(week)
    inv = db.session.get(CustomerInvoice, iid)
    number, org = inv.number, inv.organization_id
    office = week[3]
    action, hidden = _form(office, iid)
    office.post(action, data={**hidden, "note": "Fixed the HST line in QuickBooks"})
    for n in range(520):
        db.session.add(AccountingEvent(organization_id=org, kind="EXPORT", subject="customers", actor_name="synthetic", record_key=f"X{n}"))
    db.session.commit()
    assert b"Fixed the HST line in QuickBooks" in office.get(f"/accounting/invoices/{iid}").data
