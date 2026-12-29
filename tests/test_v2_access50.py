"""V2-006 D/E: a second company's technician, role switch and revocation, files and hidden costs. Synthetic only."""
from __future__ import annotations

import re
from datetime import datetime

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientLocation
from app.models.service_job import ServiceJobEntry
from app.models.user import UserMembership
from app.services import quick_quotes as qq
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh, app, world  # noqa: F401

pytestmark = pytest.mark.no_office_auth
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _call(org, admin_user, tech, name):
    c = Client(organization_id=org, name=name)
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=org, client_id=c.id, label="Site", is_service=True)
    db.session.add(loc)
    db.session.commit()
    order = sw.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary=f"{name} no heat",
                      assign_to=tech.id, start=datetime.utcnow())
    sw.technician_advance(org, order.id, user=tech, to_status="IN_PROGRESS")
    return order, c, loc


def _entries(order_id):
    db.session.expire_all()
    return ServiceJobEntry.query.filter_by(work_order_id=order_id).count()


def test_second_company_technician_files_costs_role_switch_and_revocation(app, world):
    org = world["org"]
    admin = _client_for(app, world["admin"])
    fred = _add(admin, "Fred Field (synthetic)", "fred@example.invalid", True)
    olga = _add(admin, "Olga Office (synthetic)", "olga@example.invalid", False)
    fc, oc = _client_for(app, fred), _client_for(app, olga)
    order, client_b, loc_b = _call(org, world["admin"], fred, "Harbour Customer")
    photo = sj.add_photo(org, order.id, user=fred, data=PNG, caption="Old unit")
    quote = qq.create(org, user=world["admin"], client_id=client_b.id, location_id=loc_b.id, summary="Swap unit",
                      tax_percent="13", submission_token="b-quote",
                      lines=[{"description": "Unit", "quantity": "1", "unit_price": "900"}])
    # A call in the first company that the second company must never see or touch.
    from tests.auth_fixtures import ensure_office_user
    owner = ensure_office_user()
    other_tech = _add_tech_in_org(owner)
    other, _c, _l = _call(ORG, owner, other_tech, "Other Company Customer")
    other_photo = sj.add_photo(ORG, other.id, user=other_tech, data=PNG, caption="theirs")

    _fresh(); assert oc.get("/service").status_code == 200  # the Office pages used below really exist for an office person
    _fresh(); assert oc.get(f"/service/{order.id}").status_code == 200
    # 1. Fred (field only): his Field page works and carries no money words; Office service pages are closed to him.
    _fresh(); today = fc.get("/field/today")
    body = re.sub(r"(?is)<(style|script)\b.*?</\1>", " ", today.get_data(as_text=True))
    text = re.sub(r"<[^>]+>", " ", body).lower()
    assert today.status_code == 200 and "harbour customer" in text or "no heat" in text
    for word in ("wage", "hourly", "unit cost", "unit_cost", "unit price", "margin", "loaded"):
        assert word not in text, word
    for url in (f"/service/{order.id}", f"/service/{order.id}/photos/{photo.id}", f"/service/{order.id}/invoice.pdf",
                f"/service/quotes/{quote.id}", f"/service/quotes/{quote.id}/quotation.pdf", "/service"):
        _fresh(); r = fc.get(url)
        assert r.status_code in (302, 403, 404), (url, r.status_code)
    # 2. Another company's files and calls are closed to every sign-in here, Office included.
    for client in (admin, oc, fc):
        for url in (f"/service/{other.id}", f"/service/{other.id}/photos/{other_photo.id}", f"/service/{other.id}/invoice.pdf",
                    f"/service/{order.id}/photos/{other_photo.id}"):
            _fresh(); r = client.get(url)
            assert r.status_code in (302, 403, 404), (url, r.status_code)
        _fresh(); r = client.post(f"/field/service/{other.id}/entry/time", data={"hours": "1", "submission_token": "x-1"})
        assert r.status_code in (302, 403, 404)
    assert _entries(other.id) == 1  # only the other company's own photo
    _fresh(); assert admin.get(f"/service/{order.id}/photos/{photo.id}").status_code == 200  # own company's Office can

    # 3. Fred records his own time; the second company's Office sees it.
    _fresh(); fc.post(f"/field/service/{order.id}/entry/time", data={"hours": "1.5", "note": "Swapped", "submission_token": "f-1"})
    assert _entries(order.id) == 2

    # 4. Role switch while signed in: field-only removed opens Office for him at once; marked again closes it at once.
    fm = UserMembership.query.filter_by(user_id=fred.id).one()
    _fresh(); admin.post(f"/settings/people/{fm.id}/field-only", data={"action": "clear"})
    _fresh(); assert fc.get("/service").status_code == 200
    _fresh(); admin.post(f"/settings/people/{fm.id}/field-only", data={"action": "mark"})
    _fresh(); assert fc.get("/service").status_code in (302, 403, 404)

    # 5. Revoked: his open session can no longer record, confirm or fetch anything; nothing was written.
    before = _entries(order.id)
    _fresh(); admin.post(f"/settings/people/{fm.id}/deactivate")
    for path, data in ((f"/field/service/{order.id}/entry/time", {"hours": "2", "submission_token": "f-2"}),
                       (f"/field/service/{order.id}/entry/part", {"description": "Filter", "quantity": "1", "submission_token": "f-3"}),
                       (f"/field/service/{order.id}/done", {})):
        _fresh(); r = fc.post(path, data=data)
        assert r.status_code in (302, 401, 403), path
    _fresh(); assert fc.get("/field/today").status_code in (302, 401, 403)
    assert _entries(order.id) == before
    db.session.expire_all()
    assert sw.get(org, order.id).status == "IN_PROGRESS"


def _add_tech_in_org(owner):
    from tests.auth_fixtures import create_membership, create_user
    u = create_user(email="other.tech@example.invalid", password="x-Synthetic-1!", display_name="Other Tech", is_active=True)
    create_membership(u, ORG, is_active=True)
    db.session.commit()
    return u
