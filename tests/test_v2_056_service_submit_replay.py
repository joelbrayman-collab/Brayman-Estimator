"""V2-056/059: a replayed /service/new submit never makes a second call; a fresh form is an intentional repeat."""
import re

from app import db
from app.models.service_work_order import ServiceWorkOrder, ServiceWorkOrderEvent
from tests.test_v2_m3a_service_routes import _seed
from tests.test_change_order_review_workflow import app, client  # noqa: F401


def _token(client):
    page = client.get("/service/new").get_data(as_text=True)
    return re.search(r'name="submission_token" value="([^"]+)"', page).group(1)


def _count(app):
    with app.app_context():
        return ServiceWorkOrder.query.count(), ServiceWorkOrderEvent.query.count()


def test_the_same_urgent_submit_replayed_makes_one_call_and_dispatches_once(app, client):
    cid, lid = _seed(app)
    from app.models.user import User
    with app.app_context():
        uid = User.query.filter_by(email="office@example.com").one().id
    token = _token(client)
    data = {"client_id": cid, "location_id": lid, "summary": "Burst pipe", "urgency": "URGENT", "assign_to": uid,
            "start": "2026-12-26T14:00", "submission_token": token}
    first = client.post("/service/new", data=data, follow_redirects=True)
    assert b"SC-0001 logged" in first.data and b"Dispatched" in first.data
    after_first = _count(app)
    for _ in range(3):  # double tap, retry after a timeout, back and resubmit
        again = client.post("/service/new", data=data, follow_redirects=True)
        assert again.status_code == 200 and b"already logged from this form" in again.data and b"SC-0001" in again.data
    assert _count(app) == after_first == (1, after_first[1])


def test_a_new_form_is_an_intentional_repeat_even_with_the_same_words(app, client):
    cid, lid = _seed(app)
    base = {"client_id": cid, "location_id": lid, "summary": "No heat", "urgency": "URGENT"}
    t1, t2 = _token(client), _token(client)
    assert t1 != t2
    client.post("/service/new", data={**base, "submission_token": t1})
    client.post("/service/new", data={**base, "submission_token": t2})
    assert _count(app)[0] == 2
    client.post("/service/new", data=base)  # no token at all (an old form or a script): a deliberate new call
    client.post("/service/new", data=base)
    assert _count(app)[0] == 4


def test_a_refused_submit_keeps_its_token_and_the_corrected_retry_makes_exactly_one(app, client):
    cid, lid = _seed(app)
    token = _token(client)
    bad = client.post("/service/new", data={"client_id": cid, "location_id": lid, "summary": "", "submission_token": token})
    assert b"Say what the call is for" in bad.data and f'value="{token}"'.encode() in bad.data
    assert _count(app)[0] == 0
    client.post("/service/new", data={"client_id": cid, "location_id": lid, "summary": "Fixed", "submission_token": token})
    client.post("/service/new", data={"client_id": cid, "location_id": lid, "summary": "Fixed", "submission_token": token})
    assert _count(app)[0] == 1


def test_a_token_from_another_company_never_finds_this_companys_call(app):
    from app.models.organization import Organization
    from app.services import service_work_orders as sw
    from app.models.user import User
    from app.models import Client
    from app.models.company_admin import ClientLocation
    with app.app_context():
        other = Organization(id="ORG-TOK", legal_name="Other Ltd", display_name="Other")
        db.session.add(other); db.session.commit()
        oc = Client(organization_id="ORG-TOK", name="X"); db.session.add(oc); db.session.flush()
        ol = ClientLocation(organization_id="ORG-TOK", client_id=oc.id, label="L", is_service=True); db.session.add(ol); db.session.commit()
        from tests.test_v2_m3a_service_routes import ORG
        c = Client(organization_id=ORG, name="Mine"); db.session.add(c); db.session.flush()
        l = ClientLocation(organization_id=ORG, client_id=c.id, label="M", is_service=True); db.session.add(l); db.session.commit()
        user = User(email="tok@example.invalid", display_name="Tok User", is_active=True, password_hash="x")
        db.session.add(user); db.session.commit()
        a = sw.create(ORG, user=user, client_id=c.id, location_id=l.id, summary="A", submission_token="same-token")
        b = sw.create("ORG-TOK", user=user, client_id=oc.id, location_id=ol.id, summary="B", submission_token="same-token")
        assert a.id != b.id and a.organization_id == ORG and b.organization_id == "ORG-TOK"
        assert not getattr(b, "replayed", False)
