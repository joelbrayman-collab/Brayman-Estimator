"""V2 M3-A: the service-call screens work end to end for an office user, and another company's calls stay invisible."""
from tests.service_forms import current_state as _state
from app import db
from app.models import Client
from app.models.company_admin import ClientLocation
from app.models.organization import Organization
from app.models.service_work_order import ServiceWorkOrder
from app.services import service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app, client  # noqa: F401  (shared fixtures)


def _seed(app):
    with app.app_context():
        c = Client(organization_id=ORG, name="Birch Dental")
        db.session.add(c)
        db.session.flush()
        loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Clinic", is_service=True)
        db.session.add(loc)
        db.session.commit()
        return c.id, loc.id


def test_log_dispatch_move_price_and_cancel_through_the_screens(app, client):
    cid, lid = _seed(app)
    assert client.get("/service").status_code == 200 and client.get("/service/new").status_code == 200
    r = client.post("/service/new", data={"client_id": cid, "location_id": lid, "summary": "No heat", "urgency": "URGENT"},
                    follow_redirects=True)
    assert r.status_code == 200 and b"SC-0001" in r.data and b"URGENT" in r.data
    with app.app_context():
        oid = ServiceWorkOrder.query.one().id
        me = __import__("flask_login").current_user  # not used; assign to the logged-in office user below
        from app.models.user import User
        uid = User.query.filter_by(email="office@example.com").one().id
    assert b"Dispatched" in client.post(f"/service/{oid}/assign", data={"assign_to": uid, "start": "2026-12-26T09:00"}, follow_redirects=True).data
    assert b"Scheduled" in client.get(f"/service/{oid}").data
    assert b"Enter the time" in client.post(f"/service/{oid}/assign", data={"assign_to": uid, "start": "tomorrow"}, follow_redirects=True).data
    client.post(f"/service/{oid}/move", data={"to": "IN_PROGRESS", **_state(oid)})
    assert b"In progress" in client.get("/service?status=IN_PROGRESS").data
    assert b"flat rate or time" not in client.post(f"/service/{oid}/pricing", data={"mode": "FLAT_RATE", "flat_rate": "220", **_state(oid)}, follow_redirects=True).data
    assert b"why" in client.post(f"/service/{oid}/cancel", data={"reason": "", **_state(oid)}, follow_redirects=True).data
    assert b"Call cancelled" in client.post(f"/service/{oid}/cancel", data={"reason": "Fixed itself", **_state(oid)}, follow_redirects=True).data
    assert b"Fixed itself" in client.get(f"/service/{oid}").data and b"cancelled" in client.get(f"/service/{oid}").data


def test_other_company_call_is_a_404(app, client):
    with app.app_context():
        db.session.add(Organization(id="ORG-SYNTH-3", legal_name="Third Ltd", display_name="Third"))
        db.session.flush()
        c = Client(organization_id="ORG-SYNTH-3", name="X")
        db.session.add(c)
        db.session.flush()
        loc = ClientLocation(organization_id="ORG-SYNTH-3", client_id=c.id, label="L")
        db.session.add(loc)
        db.session.flush()
        o = sw.ServiceWorkOrder(organization_id="ORG-SYNTH-3", number="SC-0001", client_id=c.id, location_id=loc.id,
                                summary="secret", created_by_name="t")
        db.session.add(o)
        db.session.commit()
        oid = o.id
    assert client.get(f"/service/{oid}").status_code == 404
    assert client.post(f"/service/{oid}/cancel", data={"reason": "x", "seen_status": "OPEN", "seen_cycle": "0"}).status_code == 404
    assert b"secret" not in client.get("/service").data
