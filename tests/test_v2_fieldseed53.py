"""V2-006 D/E: the synthetic seed's technician is a real FIELD_ONLY crew login. Real password sign-in, the Field screens still work
(time, part, photo, work done), and every Office screen, the service list, quotes and cost screens are refused. The Office login still
reaches all of them. Seed reset and the existing week tests cover the rest."""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from tests.test_v2_field_week_from_seed import PHONE  # noqa: E402
from tests.test_change_order_review_workflow import app, client  # noqa: F401,E402


def _clear():
    """The test holds one app context open and flask-login caches the signed-in user in it; production opens a new context per
    request. Clear the cache so each client is really itself (harness only)."""
    from flask import g
    g.__dict__.pop("_login_user", None)


def _go(client, method, *a, **k):
    _clear()
    return getattr(client, method)(*a, **k)


def _signed_in(app, email, password):
    c = app.test_client()
    _clear()
    r = c.post("/login", data={"email": email, "password": password})
    assert r.status_code == 302
    return c, r.headers["Location"]


def test_seeded_technician_is_field_only_and_office_is_not(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.user import User, UserMembership
    from app.services.access_domains import membership_is_field_only

    out = seed.build(str(tmp_path / "fs.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        from app.models.service_work_order import ServiceWorkOrder
        tm = UserMembership.query.join(User, User.id == UserMembership.user_id).filter(User.email == seed.TECH[0]).one()
        om = UserMembership.query.join(User, User.id == UserMembership.user_id).filter(User.email == seed.OFFICE[0]).one()
        assert membership_is_field_only(tm) and not membership_is_field_only(om)
        call = ServiceWorkOrder.query.order_by(ServiceWorkOrder.id).first()
        quote_url = "/service/quotes"
        # --- the technician, by real sign-in
        t, where = _signed_in(app, *seed.TECH)
        landing = _go(t, "get", where, follow_redirects=False)
        assert landing.status_code in (200, 302)
        if landing.status_code == 302:
            assert landing.headers["Location"].endswith("/field/today")        # the training page sends a crew login to Field
        today = _go(t, "get", "/field/today", headers=PHONE)
        assert today.status_code == 200
        for url in ("/service", quote_url, f"/service/{call.id}", f"/service/{call.id}/profit", "/accounting/invoices",
                    "/", "/projects/", "/settings/"):
            r = _go(t, "get", url)
            assert r.status_code in (302, 403, 404), url
            if r.status_code == 302:
                assert r.headers["Location"].endswith("/field/today"), url
        for url in (f"/service/{call.id}/payments", f"/service/{call.id}/invoice", "/service/quotes/new"):
            assert _go(t, "post", url, data={"amount": "1"}).status_code in (302, 403, 404), url
        # --- the Field work is still usable
        r = _go(t, "post", f"/field/service/{call.id}/entry/time", headers=PHONE, data={"hours": "1", "note": "Test", "submission_token": "fs-1"})
        assert r.status_code in (200, 302)
        r = _go(t, "post", f"/field/service/{call.id}/entry/part", headers=PHONE,
                   data={"description": "Fitting", "quantity": "2", "submission_token": "fs-2"})
        assert r.status_code in (200, 302)
        r = _go(t, "post", f"/field/service/{call.id}/entry/photo", headers=PHONE, content_type="multipart/form-data",
                   data={"photo": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 64), "p.png"), "submission_token": "fs-3"})
        assert r.status_code in (200, 302, 400)
        from app.models.service_job import ServiceJobEntry
        kinds = {e.kind for e in ServiceJobEntry.query.filter_by(work_order_id=call.id).all()}
        assert {"TIME", "PART"} <= kinds
        assert _go(t, "post", f"/field/service/{call.id}/done", headers=PHONE).status_code in (200, 302)
        # --- the office, by real sign-in, still reaches all of it (positive control for every denial above)
        o, owhere = _signed_in(app, *seed.OFFICE)
        for url in ("/service", quote_url, f"/service/{call.id}", "/accounting/invoices"):
            r = _go(o, "get", url)
            assert r.status_code == 200, (url, r.status_code, r.headers.get("Location"))
    finally:
        db.session.remove()
        ctx.pop()


def _links(client, url, **kw):
    from lxml import html as H
    r = _go(client, "get", url, **kw)
    return r, H.fromstring(r.data) if r.data else None


def test_entry_by_clicking_only_training_to_office_and_technician_today_and_a_dropped_session(tmp_path):
    """From a fresh sign-in, with no address typed: the technician registers for Field training, taps Open Field, uses the served time
    form; the session is lost mid-job and the same press after signing in again records once; the Office login taps Open the Office."""
    import v2_field_test_seed as seed
    from app import db

    out = seed.build(str(tmp_path / "fp.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        from app.models.service_job import ServiceJobEntry
        from app.models.service_work_order import ServiceWorkOrder
        call = ServiceWorkOrder.query.order_by(ServiceWorkOrder.id).first()
        # ---- technician
        t, where = _signed_in(app, *seed.TECH)
        assert where.endswith("/training")
        r, doc = _links(t, where)
        assert doc.xpath("//form[@action='/training/register']//input[@name='role'][@value='FIELD']")
        assert doc.xpath("//a[@data-open-field]")                                           # Field is one tap from the register page
        _go(t, "post", "/training/register", data={"role": "FIELD"})
        r, doc = _links(t, "/training")
        field_link = doc.xpath("//a[@data-open-field]")[0].get("href")
        r, doc = _links(t, field_link, headers=PHONE)
        assert r.status_code == 200 and field_link.endswith("/field/today")
        form = [f for f in doc.xpath("//form") if f.get("action", "").endswith(f"/field/service/{call.id}/entry/time")][0]
        hidden = {i.get("name"): i.get("value") for i in form.xpath(".//input[@type='hidden']") if i.get("name") != "csrf_token"}
        assert hidden.get("submission_token")
        # the phone goes quiet: the session is gone. The press is turned away (nothing recorded), and carries on to sign-in
        with t.session_transaction() as s:
            s.clear()
        lost = _go(t, "post", form.get("action"), headers=PHONE, data={**hidden, "hours": "1.5", "note": "Valve"})
        assert lost.status_code in (302, 401, 403) and ServiceJobEntry.query.filter_by(work_order_id=call.id).count() == 0
        assert "/login" in (lost.headers.get("Location") or "/login")
        # signs in again and presses the same served form again: recorded once, even if pressed twice
        t2, _ = _signed_in(app, *seed.TECH)
        for _i in range(2):
            _go(t2, "post", form.get("action"), headers=PHONE, data={**hidden, "hours": "1.5", "note": "Valve"})
        rows = ServiceJobEntry.query.filter_by(work_order_id=call.id, kind="TIME").all()
        assert len(rows) == 1 and str(rows[0].hours) in ("1.5", "1.50")
        # ---- office
        o, owhere = _signed_in(app, *seed.OFFICE)
        r, doc = _links(o, "/training")
        office = doc.xpath("//a[@data-open-office]")
        assert office, "the Office login needs a visible way from Training into the Office"
        assert _go(o, "get", office[0].get("href")).status_code == 200
    finally:
        db.session.remove()
        ctx.pop()


def test_change_order_to_closeout_is_reachable_by_links_from_the_project_page(tmp_path):
    import v2_field_test_seed as seed
    from app import db

    out = seed.build(str(tmp_path / "co.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        o, _ = _signed_in(app, *seed.OFFICE)
        r, doc = _links(o, f"/projects/{out['gc_project_id']}")
        assert r.status_code == 200
        hrefs = [a.get("href") for a in doc.xpath("//a[@href]")]
        wanted = {"new change order": [h for h in hrefs if "change-orders/new" in h],
                  "all change orders": [h for h in hrefs if h.startswith("/project-controls/change-orders?")],
                  "close the job": [h for h in hrefs if h.endswith("/close")],
                  "warranty": [h for h in hrefs if h.endswith("/warranty")],
                  "make an invoice": [h for h in hrefs if "/invoices/new" in h]}
        assert all(wanted.values()), wanted
        assert doc.xpath("//form[contains(@action,'/punch-list')]//input[@name='after_item_id']")
        assert doc.xpath("//form[contains(@action,'/final-walkthrough/invite')]")
        for label, found in wanted.items():
            assert _go(o, "get", found[0]).status_code == 200, label
        # positive control: the technician's login is turned back from each of them
        t, _ = _signed_in(app, *seed.TECH)
        for label, found in wanted.items():
            r = _go(t, "get", found[0])
            assert r.status_code in (302, 403) and (r.status_code == 403 or r.headers["Location"].endswith("/field/today")), label
    finally:
        db.session.remove()
        ctx.pop()
