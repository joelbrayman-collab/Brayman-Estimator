"""V2-064: the Field deficiency forms carry the call's cycle, so a tab served before the call was handed to someone else and back, or
done and sent back, cannot note or fix anything. Fresh pages and direct posts keep working. Synthetic only."""
from __future__ import annotations

from tests.test_v2_cycle74 import PHONE, _served
from tests.test_v2_field_week_from_seed import week, _login  # noqa: F401


def _events(one, action):
    from app import db
    from app.models.service_work_order import ServiceWorkOrderEvent
    db.session.expire_all()
    return ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action=action).order_by(ServiceWorkOrderEvent.id).all()


def _forms(tech, one, def_id):
    fix = _served(tech, "/field/today", f"contains(@action,'/deficiency/{def_id}/fixed')", PHONE)
    note = _served(tech, "/field/today", f"contains(@action,'/service/{one}/deficiency') and not(contains(@action,'/fixed'))", PHONE)
    return fix, note


def _open_call(week):
    seed, out, app, office, tech, public = week
    from app.models.user import User
    from app.services import service_deficiencies as sd
    from app.models.service_work_order import ServiceWorkOrder
    from app import db
    one = out["call_id"]
    tech.post(f"/field/service/{one}/start", headers=PHONE, data={})
    org = db.session.get(ServiceWorkOrder, one).organization_id
    office_user = User.query.filter_by(email=seed.OFFICE[0]).one()
    tech_user = User.query.filter_by(email=seed.TECH[0]).one()
    a = sd.note(org, one, user=tech_user, text="Loose bracket", as_technician=True)["id"]
    return one, org, a, office_user, tech_user


def _assign(office, one, to_id):
    url, form = _served(office, f"/service/{one}", "contains(@action,'/assign')")
    office.post(url, data={**form, "assign_to": str(to_id), "confirm_conflict": "1"})


def test_a_tab_served_before_a_handover_and_return_cannot_fix_or_note(week):
    seed, out, app, office, tech, public = week
    one, org, a, office_user, tech_user = _open_call(week)
    (fix_url, fix), (note_url, note) = _forms(tech, one, a)
    assert "seen_cycle" in fix and "seen_cycle" in note
    _assign(office, one, office_user.id)          # to B
    _assign(office, one, tech_user.id)            # and back to A
    assert len(_events(one, "handed over")) == 2
    r = tech.post(fix_url, headers=PHONE, data=fix, follow_redirects=True)
    tech.post(note_url, headers=PHONE, data={**note, "text": "Stale note"})
    assert b"changed after you opened this page" in r.data
    assert not _events(one, "deficiency fixed") and [e.note for e in _events(one, "deficiency noted")] == ["Loose bracket"]
    # fresh pages work
    (fix_url, fix), (note_url, note) = _forms(tech, one, a)
    tech.post(note_url, headers=PHONE, data={**note, "text": "Fresh note"})
    tech.post(fix_url, headers=PHONE, data=fix)
    assert [e.note for e in _events(one, "deficiency noted")] == ["Loose bracket", "Fresh note"]
    assert len(_events(one, "deficiency fixed")) == 1


def test_a_tab_served_before_done_and_send_back_cannot_note(week):
    seed, out, app, office, tech, public = week
    one, org, a, office_user, tech_user = _open_call(week)
    (fix_url, fix), (note_url, note) = _forms(tech, one, a)
    from app.services import service_deficiencies as sd, service_work_orders as sw
    sd.resolve(org, one, a, user=tech_user, outcome="fixed", as_technician=True)
    done_url, done = _served(tech, "/field/today", f"contains(@action,'/field/service/{one}/done')", PHONE)
    tech.post(done_url, headers=PHONE, data=done)
    sw.send_back(org, one, user=office_user, reason="Check the bracket again")
    tech.post(note_url, headers=PHONE, data={**note, "text": "Returned note"})
    assert all(e.note != "Returned note" for e in _events(one, "deficiency noted"))
    note_url, note = _served(tech, "/field/today", f"contains(@action,'/service/{one}/deficiency') and not(contains(@action,'/fixed'))", PHONE)
    tech.post(note_url, headers=PHONE, data={**note, "text": "After return"})
    assert [e.note for e in _events(one, "deficiency noted")][-1] == "After return"


def test_direct_posts_without_a_cycle_and_a_former_technician_behave(week):
    seed, out, app, office, tech, public = week
    one, org, a, office_user, tech_user = _open_call(week)
    tech.post(f"/field/service/{one}/deficiency", headers=PHONE, data={"text": "Direct note"})      # no seen_cycle: judged by assignment only
    assert "Direct note" in [e.note for e in _events(one, "deficiency noted")]
    _assign(office, one, office_user.id)
    tech.post(f"/field/service/{one}/deficiency", headers=PHONE, data={"text": "Too late"})
    tech.post(f"/field/service/{one}/deficiency/{a}/fixed", headers=PHONE, data={})
    assert "Too late" not in [e.note for e in _events(one, "deficiency noted")] and not _events(one, "deficiency fixed")
