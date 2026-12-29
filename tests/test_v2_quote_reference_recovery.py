"""B/D defect afc7479: an accepted quote whose address or contact is removed on Contacts and sites must still become ONE call.
Removing an address that open work uses is refused plainly; removing a contact stays allowed, and the accepted quote then shows a
visible recovery (bring the contact or address back, or make the call without a contact, said out loud). Nothing is substituted
silently, the accepted terms never change, an inactive contact is never a recipient, closed work does not block removal, and a
field-only user or another company can do none of it. Synthetic; nothing is sent. Zero skips."""
from __future__ import annotations

import pytest
from lxml import html as lxml_html

from tests.test_v2_field_week_from_seed import week, _Fresh, _login, PHONE  # noqa: F401
from tests.test_v2_quote_recipient import _mk, _page


def _accept(week, name):
    seed, out, app, office, tech, public = week
    from app.models.user import User
    from app.services import quick_quotes as qq
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    q, c, k = _mk(week, name=name)
    qq.record_acceptance(ORG, q.id, user=User.query.filter_by(email=seed.OFFICE[0]).one(), accepted_by="Pat Contact", how="Phone")
    return q, c, k


def _calls(q):
    from app.models.service_work_order import ServiceWorkOrder
    return ServiceWorkOrder.query.filter_by(client_id=q.client_id).all()


def _state(q):
    from app import db
    from app.models.quick_quote import QuickQuote
    db.session.expire_all()
    return db.session.get(QuickQuote, q.id)


def _convert(office, q, **extra):
    return office.post(f"/service/quotes/{q.id}/convert", data=extra, follow_redirects=True)


def _remove_site(office, c, loc_id):
    return office.post(f"/clients/{c.id}/sites/{loc_id}/remove", data={})


def _remove_contact(office, c, k):
    return office.post(f"/clients/{c.id}/contacts/{k.id}/remove", data={})


def test_removing_the_site_of_an_accepted_quote_is_refused_and_the_call_still_converts(week):
    q, c, k = _accept(week, "Site Guard Co")
    office = week[3]
    r = _remove_site(office, c, q.location_id)
    assert r.status_code == 400 and b"still using this address" in r.data
    from app.models.company_admin import ClientLocation
    assert ClientLocation.query.get(q.location_id).is_active
    assert b"Call SC-" in _convert(office, q).data and len(_calls(q)) == 1
    assert _state(q).status == "CONVERTED"


def test_removing_the_contact_leaves_the_quote_accepted_with_a_visible_recovery_and_no_call(week):
    q, c, k = _accept(week, "Contact Gone Co")
    office = week[3]
    assert _remove_contact(office, c, k).status_code == 302                      # contact removal still works
    from app.services import quick_quotes as qq
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    assert "no longer an active contact" in qq.resolve_recipient(ORG, _state(q))["reason"]   # never a recipient
    page = _page(office, q.id)
    assert page.xpath("//*[@data-quote-recovery]//form[@data-restore='contact']") and page.xpath("//*[@data-without-contact]")
    r = _convert(office, q)                                                        # the old control, pressed anyway
    assert b"Nothing was made" in r.data and _calls(q) == [] and _state(q).status == "ACCEPTED"
    assert _state(q).contact_id == k.id                                            # accepted terms untouched, no substitution


def test_bringing_the_contact_back_then_a_double_press_makes_exactly_one_call_with_that_contact(week):
    q, c, k = _accept(week, "Contact Back Co")
    office = week[3]
    _remove_contact(office, c, k)
    r = office.post(f"/service/quotes/{q.id}/restore", data={"kind": "contact"}, follow_redirects=True)
    assert b"Pat Contact is back" in r.data and not _page(office, q.id).xpath("//*[@data-quote-recovery]")
    _convert(office, q)
    again = _convert(office, q)
    assert b"Nothing was made twice" in again.data and len(_calls(q)) == 1 and _calls(q)[0].contact_id == k.id


def test_making_the_call_without_the_contact_is_explicit_recorded_and_retry_safe(week):
    q, c, k = _accept(week, "No Contact Call Co")
    office = week[3]
    _remove_contact(office, c, k)
    before = (_state(q).summary, _state(q).accepted_by_name, _state(q).tax_percent)
    _convert(office, q, without_contact="yes")
    _convert(office, q, without_contact="yes")
    calls = _calls(q)
    assert len(calls) == 1 and calls[0].contact_id is None and calls[0].location_id == q.location_id
    detail = office.get(f"/service/{calls[0].id}").data
    assert b"was removed as a contact" in detail
    assert (_state(q).summary, _state(q).accepted_by_name, _state(q).tax_percent) == before and _state(q).contact_id == k.id


def test_an_address_already_removed_before_this_fix_is_recoverable_and_a_billing_only_one_too(week):
    from app import db
    from app.models.company_admin import ClientLocation
    q, c, k = _accept(week, "Legacy Site Co")
    office = week[3]
    loc = ClientLocation.query.get(q.location_id)
    loc.is_active = False                                                          # what the old Remove left behind
    db.session.commit()
    assert b"Nothing was made" in _convert(office, q).data and _calls(q) == []
    assert _page(office, q.id).xpath("//*[@data-quote-recovery]//form[@data-restore='site']")
    assert b"Shop is back" in office.post(f"/service/quotes/{q.id}/restore", data={"kind": "site"}, follow_redirects=True).data
    assert ClientLocation.query.get(q.location_id).is_active
    assert len(_calls(q)) == 0 and b"Call SC-" in _convert(office, q).data and len(_calls(q)) == 1
    # billing-only after the quote: the same recovery, and it comes back as a service address
    q2, c2, k2 = _accept(week, "Billing Flip Co")
    loc2 = ClientLocation.query.get(q2.location_id)
    loc2.is_service, loc2.is_billing = False, True
    db.session.commit()
    assert b"billing address only" in _convert(office, q2).data and _calls(q2) == []
    office.post(f"/service/quotes/{q2.id}/restore", data={"kind": "site"})
    assert ClientLocation.query.get(q2.location_id).is_service
    assert b"Call SC-" in _convert(office, q2).data


def test_closed_work_does_not_block_removal_and_open_work_does(week):
    from app.services import quick_quotes as qq
    from app.models.user import User
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    seed, out, app, office, tech, public = week
    q, c, k = _mk(week, name="Declined Co")                                       # a DRAFT uses it: refused
    assert _remove_site(office, c, q.location_id).status_code == 400
    qq.record_decline(ORG, q.id, user=User.query.filter_by(email=seed.OFFICE[0]).one(), reason="Too dear")
    assert _remove_site(office, c, q.location_id).status_code == 302              # declined = closed: now allowed
    from app.models.company_admin import ClientLocation
    assert not ClientLocation.query.get(q.location_id).is_active


def test_a_field_only_user_and_another_company_cannot_restore_or_remove(week):
    seed, out, app, office, tech, public = week
    q, c, k = _accept(week, "Roles Co")
    _remove_contact(office, c, k)
    from app import db
    from app.models.user import User, UserMembership, UserMembershipAccessDomainGrant
    from app.services.access_domains import MEMBERSHIP_RESTRICTION_FIELD_ONLY
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    tech_user = User.query.filter_by(email=seed.TECH[0]).one()
    m = UserMembership.query.filter_by(user_id=tech_user.id, organization_id=ORG, is_active=True).one()
    # The field-week seed already restricts this technician. Verify the precondition before trying each action.
    assert UserMembershipAccessDomainGrant.query.filter_by(
        user_membership_id=m.id, domain_key=MEMBERSHIP_RESTRICTION_FIELD_ONLY
    ).count() == 1
    for r in (tech.post(f"/service/quotes/{q.id}/restore", data={"kind": "contact"}),
              tech.post(f"/clients/{c.id}/contacts/{k.id}/remove", data={}),
              tech.post(f"/clients/{c.id}/sites/{q.location_id}/remove", data={}),
              tech.post(f"/service/quotes/{q.id}/convert", data={"without_contact": "yes"})):
        assert r.status_code in (302, 403, 404), (r.request.path, r.status_code)
    from app.models.company_admin import ClientContact, ClientLocation
    from app import db
    db.session.expire_all()
    assert not db.session.get(ClientContact, k.id).is_active and db.session.get(ClientLocation, q.location_id).is_active
    assert _calls(q) == [] and _state(q).status == "ACCEPTED"
    from app.services import quick_quotes as qq
    with pytest.raises(Exception, match="Not found"):
        qq.restore_reference("ORG-SYNTH-8", q.id, "contact", user=User.query.filter_by(email=seed.OFFICE[0]).one())
