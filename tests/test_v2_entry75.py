"""Stale Field entry pages and stale assignment pages around a send-back, a withdrawal and a handover that returns, on the SYNTHETIC
seed. Valid correction and retry still work; nothing is billed twice; no entry is silently lost. Nothing is sent."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import re
from decimal import Decimal as D

from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_cycle74 import _served, _work_done_form
from tests.test_v2_field_week_from_seed import PHONE, _login, _ok, week  # noqa: F401

REPLAY_MESSAGE = "This form was already used. Nothing new was saved. Check the call before entering any changes."


def _last_flash(r):
    """The newest message the page shows (earlier presses that were not followed leave their messages queued)."""
    found = [m.decode().strip() for m in re.findall(rb"field-flash[^>]*>([^<]*)", r.data) if m.strip()]
    return found[-1] if found else ""


def _entry_form(tech, kind):
    return _served(tech, "/field/today", f"contains(@action,'/entry/{kind}')", PHONE)


def _count(one, **kw):
    from app.models.service_job import ServiceJobEntry
    return ServiceJobEntry.query.filter_by(work_order_id=one, **kw).count()


def test_an_old_entry_page_pressed_after_a_send_back_says_so_and_the_corrected_entry_is_billed_once(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobEntry, ServiceJobInvoice
    one = out["call_id"]
    url, old = _entry_form(tech, "time")                     # the page the technician keeps open
    _ok(tech.post(url, headers=PHONE, data={**old, "hours": "15", "note": "Thermostat"}))
    assert _count(one, kind="TIME") == 1
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    bad = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").one()
    _ok(office.post(f"/service/{one}/pricing", data={"mode": "TIME_MATERIALS", **_state(one)}))
    _ok(office.post(f"/service/{one}/entries/{bad.id}/review", data={"decision": "reject", "note": "Should be 1.5"}))
    _ok(office.post(f"/service/{one}/send-back", data={"reason": "Hours were mistyped"}))
    # the OLD page pressed again: the entry was sent back, the page says so and adds nothing
    r = tech.post(url, headers=PHONE, data={**old, "hours": "15", "note": "Thermostat"}, follow_redirects=True)
    assert "sent back or taken back" in _last_flash(r)
    assert _count(one, kind="TIME") == 1
    # a fresh page, corrected; a double tap of the SAME fresh page is one entry
    url2, fresh = _entry_form(tech, "time")
    assert fresh["submission_token"] != old["submission_token"]
    for expected in ("Saved.", REPLAY_MESSAGE):
        r = tech.post(url2, headers=PHONE, data={**fresh, "hours": "1.5", "note": "Thermostat"}, follow_redirects=True)
        assert _last_flash(r) == expected
    assert _count(one, kind="TIME") == 2 and _count(one, kind="TIME", status="SUBMITTED") == 1
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    good = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME", status="SUBMITTED").one()
    _ok(office.post(f"/service/{one}/entries/{good.id}/review", data={"decision": "approve"}))
    _ok(office.post(f"/service/{one}/customer-approval", data={"approved_by": "Dr. Synthetic", **_state(one)}))
    for _ in range(2):
        _ok(office.post(f"/service/{one}/invoice", data={"bill_rate": "75", "tax_percent": "13", "billed_to_email": "customer@synthetic.test", **_state(one)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=one).one()
    assert D(inv.subtotal) == D("112.50")                      # 1.5 h once; the 15 h never bills


def test_part_and_photo_pages_after_work_done_and_a_withdrawn_entry_are_safe_and_nothing_is_lost(week):
    seed, out, app, office, tech, public = week
    import io
    from app import db
    from app.models.service_job import ServiceJobEntry
    from app.models.service_work_order import ServiceWorkOrder, ServiceWorkOrderEvent
    one = out["call_id"]
    purl, pold = _entry_form(tech, "part")
    tourl, told = _entry_form(tech, "time")
    _ok(tech.post(tourl, headers=PHONE, data={**told, "hours": "1", "note": "Look"}))
    e = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").one()
    # a mistyped entry taken back: the second press (an old tab) is refused and records nothing more
    wurl = f"/field/service/{one}/entry/{e.id}/withdraw"
    _ok(tech.post(wurl, headers=PHONE))
    again = tech.post(wurl, headers=PHONE, follow_redirects=True)
    assert "already answered" in _last_flash(again)
    assert ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action="entry withdrawn").count() == 1
    r = tech.post(tourl, headers=PHONE, data={**told, "hours": "1", "note": "Look"}, follow_redirects=True)   # old page, withdrawn entry
    assert "sent back or taken back" in _last_flash(r) and _count(one, kind="TIME") == 1
    # Work done; the old part and photo pages are refused (the call is not in progress), and nothing is added
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    r = tech.post(purl, headers=PHONE, data={**pold, "description": "Igniter", "quantity": "1"}, follow_redirects=True)
    assert _count(one, kind="PART") == 0 and "in progress" in _last_flash(r).lower()
    r = tech.post(f"/field/service/{one}/entry/photo", headers=PHONE, content_type="multipart/form-data",
                  data={"photo": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 64), "p.png"), "submission_token": "e75-ph"}, follow_redirects=True)
    assert _count(one, kind="PHOTO") == 0
    r = tech.post(wurl, headers=PHONE, follow_redirects=True)                    # a withdrawal of an answered entry stays a no-op
    assert _count(one, kind="TIME", status="REJECTED") == 1
    # after the send-back the SAME old part page (never used) is now stale: it adds nothing and repeats what was typed;
    # a fresh page is the way in, and its double tap is one entry
    _ok(office.post(f"/service/{one}/send-back", data={"reason": "Add the igniter"}))
    r = tech.post(purl, headers=PHONE, data={**pold, "description": "Igniter", "quantity": "1"}, follow_redirects=True)
    assert _last_flash(r).startswith("NOT SAVED: 1 x Igniter") and _count(one, kind="PART") == 0
    purl2, pfresh = _entry_form(tech, "part")
    for expected in ("Saved.", REPLAY_MESSAGE):
        r = tech.post(purl2, headers=PHONE, data={**pfresh, "description": "Igniter", "quantity": "1"}, follow_redirects=True)
        assert _last_flash(r) == expected
    assert _count(one, kind="PART") == 1
    # an entry the office has approved cannot be taken back from an old tab
    part = ServiceJobEntry.query.filter_by(work_order_id=one, kind="PART").one()
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    _ok(office.post(f"/service/{one}/entries/{part.id}/review", data={"decision": "approve", "unit_cost": "10", "unit_price": "15"}))
    r = tech.post(f"/field/service/{one}/entry/{part.id}/withdraw", headers=PHONE, follow_redirects=True)
    db.session.expire_all()
    assert db.session.get(ServiceJobEntry, part.id).status == "APPROVED"


def test_a_handover_that_returns_makes_every_old_page_stale_and_work_is_not_lost(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobEntry
    from app.models.service_work_order import ServiceWorkOrder
    from app.models.user import User, UserMembership
    from app.services import service_work_orders as sw
    from app.services.access_domains import set_field_only
    from tests.auth_fixtures import create_membership, create_user
    from tests.test_v2_field_week_from_seed import _Fresh
    one = out["call_id"]
    org = db.session.get(ServiceWorkOrder, one).organization_id
    office_user = User.query.filter_by(email=seed.OFFICE[0]).one()
    a = User.query.filter_by(email=seed.TECH[0]).one()
    b = create_user(email="second.tech@synthetic.test", password="Synthetic-Tech-2!", display_name="Second Tech", is_active=True)
    mem = create_membership(b, org, is_active=True)
    db.session.commit()
    assert set_field_only(mem, True, office_user) is True
    db.session.commit()
    phone_b = _Fresh(app.test_client())
    _login(phone_b.c, app, "second.tech@synthetic.test")
    status = lambda: (db.session.expire_all(), db.session.get(ServiceWorkOrder, one).assigned_user_id)[1]
    # A enters time and keeps two pages open: the Work done page and the Office keeps the hand-over page
    _ok(tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1", "note": "A's hour", "submission_token": "e75-a"}))
    done_url, done_old = _work_done_form(tech, one)
    old_forms = {k: _entry_form(tech, k) for k in ("time", "part")}
    _w = _served(tech, "/field/today", "contains(@action,'/withdraw')", PHONE)
    old_withdraw = _w[1]
    ho_url, ho_old = _served(office, f"/service/{one}", "@data-handover")
    # the office hands it to B; B's entry stands beside A's; the office hands it back to A (the call has changed hands twice)
    _ok(office.post(ho_url, data={**ho_old, "assign_to": str(b.id), "confirm_conflict": "1"}))
    assert status() == b.id
    # A's old Work done page cannot send B's call on, and A cannot enter anything on it
    r = tech.post(done_url, headers=PHONE, data=done_old, follow_redirects=True)
    assert db.session.get(ServiceWorkOrder, one).status == "IN_PROGRESS"
    assert b"no longer assigned to you" in r.data or b"changed after you opened" in r.data
    _ok(phone_b.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "2", "note": "B's two hours", "submission_token": "e75-b"}))
    ho2_url, ho2 = _served(office, f"/service/{one}", "@data-handover")
    _ok(office.post(ho2_url, data={**ho2, "assign_to": str(a.id), "confirm_conflict": "1"}))
    assert status() == a.id
    # the Office's FIRST hand-over page (served when A held it) is stale now although A holds it again: it must not move it to B a second time
    r = office.post(ho_url, data={**ho_old, "assign_to": str(b.id), "confirm_conflict": "1"}, follow_redirects=True)
    assert status() == a.id and b"changed after you opened" in r.data
    # A's old Work done page is also stale (the call changed hands since), a fresh one works, and nothing entered is lost
    r = tech.post(done_url, headers=PHONE, data=done_old, follow_redirects=True)
    assert db.session.get(ServiceWorkOrder, one).status == "IN_PROGRESS" and b"changed after you opened" in r.data
    assert _count(one, kind="TIME") == 2                                   # A's hour and B's two hours both remain
    # A's old entry pages and old Take back page (served before the call went A to B to A) add and remove nothing
    for kind, body in (("time", {"hours": "9", "note": "stale"}), ("part", {"quantity": "1", "description": "stale part"})):
        r = tech.post(old_forms[kind][0], headers=PHONE, data={**old_forms[kind][1], **body}, follow_redirects=True)
        assert _last_flash(r).startswith("NOT SAVED")
    assert _count(one, kind="PART") == 0 and _count(one, kind="TIME") == 2
    a_hour = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME", entered_by_user_id=a.id).one()
    r = tech.post(f"/field/service/{one}/entry/{a_hour.id}/withdraw", headers=PHONE, data=old_withdraw, follow_redirects=True)
    db.session.expire_all()
    assert db.session.get(ServiceJobEntry, a_hour.id).status == "SUBMITTED" and "NOT SAVED" not in _last_flash(r) and "changed after" in _last_flash(r)
    u2, fresh = _work_done_form(tech, one)
    _ok(tech.post(u2, headers=PHONE, data=fresh))
    db.session.expire_all()
    assert db.session.get(ServiceWorkOrder, one).status == "AWAITING_APPROVAL"
    names = {x.entered_by_name for x in ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").all()}
    assert len(names) == 2                                                  # each hour still belongs to the person who worked it
    # the seed's reset guard allows only its two sign-ins: remove the extra synthetic person again
    for x in ServiceJobEntry.query.filter_by(entered_by_user_id=b.id).all():
        x.entered_by_user_id = None
    from app.models.service_work_order import ServiceWorkOrder as _W
    _W.query.filter_by(assigned_user_id=b.id).update({"assigned_user_id": None})
    db.session.delete(mem)
    db.session.delete(b)
    db.session.commit()


def test_second_tab_left_open_before_work_done_cannot_add_or_withdraw_after_the_send_back(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobEntry, ServiceJobInvoice
    one = out["call_id"]
    t_url, t_old = _entry_form(tech, "time")
    p_url, p_old = _entry_form(tech, "part")
    f_old_token = "f-old-tab"
    _ok(tech.post(t_url, headers=PHONE, data={**t_old, "hours": "2", "note": "Diagnose"}))
    _ok(tech.post(p_url, headers=PHONE, data={**p_old, "quantity": "1", "description": "Wrong igniter"}))
    # the SECOND tab is opened now (submitted time and part are on the page, with their Take back buttons) and left open
    tab2 = {k: _entry_form(tech, k) for k in ("time", "part")}
    withdraw2 = _served(tech, "/field/today", "contains(@action,'/withdraw')", PHONE)
    time_entry = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").one()
    part_entry = ServiceJobEntry.query.filter_by(work_order_id=one, kind="PART").one()
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    _ok(office.post(f"/service/{one}/pricing", data={"mode": "TIME_MATERIALS", **_state(one)}))
    _ok(office.post(f"/service/{one}/entries/{time_entry.id}/review", data={"decision": "approve"}))
    _ok(office.post(f"/service/{one}/entries/{part_entry.id}/review", data={"decision": "reject", "note": "Wrong part"}))
    _ok(office.post(f"/service/{one}/send-back", data={"reason": "Wrong igniter fitted"}))
    # exact replay of an entry that WAS saved (same token, old page) still returns the earlier entry: no second row, no refusal
    r = tech.post(t_url, headers=PHONE, data={**t_old, "hours": "2", "note": "Diagnose"}, follow_redirects=True)
    assert _last_flash(r) == REPLAY_MESSAGE and _count(one, kind="TIME") == 1
    # but the second tab cannot add new time, a new part or a photo, and says exactly what was not saved
    r = tech.post(tab2["time"][0], headers=PHONE, data={**tab2["time"][1], "hours": "5", "note": "Extra"}, follow_redirects=True)
    assert _last_flash(r).startswith("NOT SAVED: 5 h Extra")
    r = tech.post(tab2["part"][0], headers=PHONE, data={**tab2["part"][1], "quantity": "1", "description": "Another"}, follow_redirects=True)
    assert _last_flash(r).startswith("NOT SAVED: 1 x Another")
    import io
    r = tech.post(f"/field/service/{one}/entry/photo", headers=PHONE, content_type="multipart/form-data",
                  data={"photo": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 64), "p.png"), "submission_token": f_old_token, "seen_cycle": "1"},
                  follow_redirects=True)
    assert _last_flash(r).startswith("NOT SAVED") and _count(one, kind="PHOTO") == 0
    assert _count(one, kind="TIME") == 1 and _count(one, kind="PART") == 1
    # the second tab cannot take back the original time entry without having seen the correction round
    db.session.expire_all()
    r = tech.post(f"/field/service/{one}/entry/{time_entry.id}/withdraw", headers=PHONE, data=withdraw2[1], follow_redirects=True)
    db.session.expire_all()
    assert db.session.get(ServiceJobEntry, time_entry.id).status == "APPROVED"
    # fresh pages work: the corrected part, a photo, and a double tap is still one entry
    fp_url, fp = _entry_form(tech, "part")
    for expected in ("Saved.", REPLAY_MESSAGE):
        r = tech.post(fp_url, headers=PHONE, data={**fp, "quantity": "1", "description": "Right igniter"}, follow_redirects=True)
        assert _last_flash(r) == expected
    ph_page = _served(tech, "/field/today", "contains(@action,'/entry/photo')", PHONE)
    r = tech.post(ph_page[0], headers=PHONE, content_type="multipart/form-data",
                  data={**ph_page[1], "photo": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 64), "p.png")}, follow_redirects=True)
    assert _last_flash(r) == "Saved." and _count(one, kind="PHOTO") == 1
    assert _count(one, kind="PART") == 2 and _count(one, kind="PART", status="SUBMITTED") == 1
    # a fresh Take back works on an own unreviewed entry; then done, review, invoice once
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    good = ServiceJobEntry.query.filter_by(work_order_id=one, kind="PART", status="SUBMITTED").one()
    _ok(office.post(f"/service/{one}/entries/{good.id}/review", data={"decision": "approve", "unit_cost": "40", "unit_price": "60"}))
    _ok(office.post(f"/service/{one}/customer-approval", data={"approved_by": "Dr. Synthetic", **_state(one)}))
    for _ in range(2):
        _ok(office.post(f"/service/{one}/invoice", data={"bill_rate": "75", "tax_percent": "13", "billed_to_email": "customer@synthetic.test", **_state(one)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=one).one()
    assert D(inv.subtotal) == D("210.00")            # 2 h x 75 + the right igniter 60; the wrong one and the stale extras never bill


def test_a_fresh_take_back_works_after_a_send_back_and_the_old_one_does_not(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobEntry
    one = out["call_id"]
    t_url, t = _entry_form(tech, "time")
    _ok(tech.post(t_url, headers=PHONE, data={**t, "hours": "1", "note": "Look"}))
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    _ok(office.post(f"/service/{one}/send-back", data={"reason": "Redo"}))
    e = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").one()
    fresh = _served(tech, "/field/today", "contains(@action,'/withdraw')", PHONE)
    assert fresh[1]["seen_cycle"] == "2"
    _ok(tech.post(fresh[0], headers=PHONE, data=fresh[1]))
    db.session.expire_all()
    assert db.session.get(ServiceJobEntry, e.id).status == "REJECTED"
