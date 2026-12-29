"""V2-098 FC-029: pilot_reads.answer(question). Positive controls for each kind of question, then the walls: Field-only, other company
(same names and numbers), switched and revoked memberships, private figures, no writes, never raises. Synthetic only."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal as D

import pytest
from flask_login import login_user, logout_user

from app import db
from app.models import Client, Project
from app.models.company_admin import ClientLocation
from app.models.organization import Organization
from app.models.user import User, UserMembership
from app.services import accounting as acc
from app.services import quick_quotes as qq
from app.services import service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.pilot_reads import answer
from tests.auth_fixtures import create_membership, create_user
from tests.test_accounting_quickbooks import app, job, people  # noqa: F401

pytestmark = pytest.mark.no_office_auth

OTHER = "ORG-PILOT-B"
NAME = "Marsh Family (synthetic)"


def _party(org, name=NAME):
    c = Client(organization_id=org, name=name)
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=org, client_id=c.id, label="Main", is_service=True)
    db.session.add(loc)
    db.session.commit()
    return c, loc


def _as(app, user):
    """Answer as this signed-in person, inside a request."""
    class _Ctx:
        def __enter__(self_inner):
            self_inner.ctx = app.test_request_context("/")
            self_inner.ctx.push()
            login_user(user)
            return answer

        def __exit__(self_inner, *a):
            logout_user()
            self_inner.ctx.pop()
    return _Ctx()


@pytest.fixture
def world(app, people, job):
    ben, kev = people["ben"], people["kev"]
    c, loc = _party(ORG)
    mine = sw.create(ORG, user=ben, client_id=c.id, location_id=loc.id, summary="No heat in the clinic", assign_to=kev.id,
                     start=datetime(2026, 12, 28, 14, 0))
    theirs = sw.create(ORG, user=ben, client_id=c.id, location_id=loc.id, summary="Leaking tap upstairs")
    quote = qq.create(ORG, user=ben, client_id=c.id, location_id=loc.id, summary="Replace two outlets", tax_percent="13",
                      lines=[{"description": "Outlet", "quantity": "2", "unit_price": "75"}])
    inv = acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30")
    inv.status = "SENT"
    # a second company with the SAME names, and its own numbers
    db.session.add(Organization(id=OTHER, legal_name="Other Co Ltd (synthetic)", display_name="Other Co"))
    db.session.commit()
    cy = create_user(email="cy@example.invalid", password="Pw-pilot-reads-1!", display_name="Cy Other", is_active=True)
    create_membership(cy, OTHER, is_active=True)
    db.session.commit()
    bc, bloc = _party(OTHER)
    b_call = sw.create(OTHER, user=cy, client_id=bc.id, location_id=bloc.id, summary="Boiler noise at Other Co")
    b_quote = qq.create(OTHER, user=cy, client_id=bc.id, location_id=bloc.id, summary="Other Co quote", tax_percent="13",
                        lines=[{"description": "Thing", "quantity": "1", "unit_price": "10"}])
    b_project = Project(name="Marsh Deck (synthetic)", client_id=bc.id, organization_id=OTHER, status="Active",
                        project_number="B-0001", address="9 Other Rd")
    db.session.add(b_project)
    db.session.commit()
    return dict(ben=ben, kev=kev, cy=cy, mine=mine, theirs=theirs, quote=quote, inv=inv, project=job["project"],
                b_call=b_call, b_quote=b_quote, b_project=b_project)


def _urls(res):
    return [link["url"] for link in res["links"]]


def test_office_member_gets_calls_quotes_invoices_projects_and_how_to(app, world):
    w = world
    with _as(app, w["ben"]) as ask:
        res = ask("What service calls are open?")
        assert isinstance(res["text"], str) and "No heat in the clinic" in res["text"] and "Leaking tap upstairs" in res["text"]
        assert f"/service/{w['mine'].id}" in "".join(_urls(res)) and "Boiler noise" not in res["text"]
        assert all(set(link) == {"label", "url"} for link in res["links"])
        one = ask(f"call {w['mine'].number}")
        assert "No heat in the clinic" in one["text"] and "Leaking tap" not in one["text"]
        by_name = ask("service calls for Marsh Family")
        assert "No heat" in by_name["text"]
        assert "No service call matches" in ask("calls for Nobody Anywhere")["text"]
        q = ask(f"quote {w['quote'].number}")
        assert "Replace two outlets" in q["text"] and f"/service/quotes/{w['quote'].id}" in "".join(_urls(q))
        assert w["inv"].number not in ask("paid invoices")["text"]
        assert w["inv"].number not in ask("How do I create an invoice?")["text"]
        inv = ask("unpaid invoices")
        assert w["inv"].number in inv["text"] and "balance $" in inv["text"] and f"/accounting/invoices/{w['inv'].id}" in "".join(_urls(inv))
        assert w["inv"].number in ask(f"invoice {w['inv'].number}")["text"]
        proj = ask("find project Marsh Deck")
        assert "Marsh Deck (synthetic)" in proj["text"] and f"/projects/{w['project'].id}" in "".join(_urls(proj))
        how = ask("How do I invite my people?")
        assert how["text"] and "Boiler" not in how["text"] and "Add a person" in how["text"]
        assert "Not Yet Live" not in ask("how do I send my hours")["text"]
        assert isinstance(ask("")["text"], str) and isinstance(ask("zzzz qqqq")["text"], str)


def test_field_only_member_sees_only_their_own_calls_and_field_help(app, world):
    w = world
    with _as(app, w["kev"]) as ask:
        mine = ask("what calls do I have today?")
        assert "No heat in the clinic" in mine["text"] and "Leaking tap" not in mine["text"]
        assert any(link["url"].endswith("/field/today") for link in mine["links"])
        assert "/service/" not in "".join(_urls(mine))
        for q in ("unpaid invoices", f"quote {w['quote'].number}", "find project Marsh Deck", f"invoice {w['inv'].number}"):
            r = ask(q)
            assert "office information" in r["text"] and r["links"] == [] and w["inv"].number not in r["text"], q
        number = ask(f"call {w['theirs'].number}")
        assert "Leaking tap" not in number["text"]                  # someone else's call is not theirs to read
        howto = ask("how do I send my hours")
        assert howto["text"] and "Invite" not in howto["text"].split("\n")[0]
    with _as(app, w["ben"]) as ask:                                   # control: the same questions answer for Office
        assert w["inv"].number in ask("unpaid invoices")["text"]


def test_other_company_with_the_same_names_never_appears_in_either_direction(app, world):
    w = world
    with _as(app, w["ben"]) as ask:
        for q in ("open service calls", "calls for Marsh Family", "quotes", "find project Marsh Deck", "quote " + w["b_quote"].number,
                  "calls for Other Co"):
            res = ask(q)
            blob = res["text"] + " ".join(_urls(res))
            assert "Boiler noise" not in blob and "Other Co quote" not in blob and "9 Other Rd" not in blob and "B-0001" not in blob, q
        assert f"/projects/{w['b_project'].id}" not in "".join(_urls(ask("project Marsh")))
        assert "Marsh Deck" in ask("project Marsh")["text"]
    with _as(app, w["cy"]) as ask:
        calls = ask("open service calls")
        assert "Boiler noise" in calls["text"] and "No heat" not in calls["text"] and "Leaking" not in calls["text"]
        assert "Other Co quote" in ask("quotes")["text"] and "Replace two outlets" not in ask("quotes")["text"]
        proj = ask("project Marsh")
        assert "B-0001" in proj["text"] and w["project"].project_number not in proj["text"] and f"/projects/{w['project'].id}" not in "".join(_urls(proj))
        assert w["inv"].number not in ask("unpaid invoices")["text"]
        assert "No invoice matches" in ask("unpaid invoices")["text"]


def test_switched_revoked_inactive_and_ambiguous_memberships_fail_closed(app, world):
    w = world
    ben_m = UserMembership.query.filter_by(user_id=w["ben"].id, organization_id=ORG).one()
    with _as(app, w["ben"]) as ask:
        assert "No heat" in ask("open service calls")["text"]
    # switched: the same person's single active membership moves to the other company
    ben_m.is_active = False
    other_m = create_membership(w["ben"], OTHER, is_active=True)
    db.session.commit()
    with _as(app, w["ben"]) as ask:
        res = ask("open service calls")
        assert "Boiler noise" in res["text"] and "No heat" not in res["text"]
        assert "Marsh Deck" in ask("project Marsh")["text"] and "Deck (synthetic)" in ask("project Marsh")["text"]
        assert w["inv"].number not in ask("unpaid invoices")["text"]
    # ambiguous: two active memberships are refused, never guessed
    ben_m.is_active = True
    db.session.commit()
    with _as(app, w["ben"]) as ask:
        res = ask("open service calls")
        assert "can't look anything up" in res["text"] and res["links"] == [] and "No heat" not in res["text"] and "Boiler" not in res["text"]
    # revoked: no active membership
    ben_m.is_active = False
    other_m.is_active = False
    db.session.commit()
    with _as(app, w["ben"]) as ask:
        assert "can't look anything up" in ask("quotes")["text"]
    # a deactivated person
    ben_m.is_active = True
    w["ben"].is_active = False
    db.session.commit()
    with _as(app, w["ben"]) as ask:
        assert "can't look anything up" in ask("open service calls")["text"]
    # signed out
    with app.test_request_context("/"):
        r = answer("open service calls")
        assert "can't look anything up" in r["text"] and r["links"] == []
    # restored: positive control
    w["ben"].is_active = True
    db.session.commit()
    with _as(app, w["ben"]) as ask:
        assert "No heat" in ask("open service calls")["text"]


def test_private_figures_are_refused_and_nothing_is_written_and_nothing_raises(app, world):
    w = world
    from sqlalchemy import inspect as sa_inspect
    tables = [t for t in sa_inspect(db.engine).get_table_names() if not t.startswith("alembic")]
    counts = lambda: {t: db.session.execute(db.text(f'SELECT COUNT(*) FROM "{t}"')).scalar() for t in tables}
    before = counts()
    with _as(app, w["ben"]) as ask:
        for q in ("What is Kevin's hourly wage?", "show the labour rate", "what is the profit on the Marsh deck", "payroll for this week",
                  "what's our margin on invoices", "how much does the call cost us"):
            r = ask(q)
            assert "can't answer questions about wages" in r["text"] and r["links"] == [], q
        weird = ["%", "_", "'; DROP TABLE users; --", "call SWO-99999999999999999999", "quote " + "A" * 5000, "invoice ---", None, 123,
                 "calls for %", "project ?????", "\x00\x01 calls", "how do I " + "x " * 400]
        for q in weird:
            r = ask(q)
            assert isinstance(r["text"], str) and isinstance(r["links"], list) and all(set(l) == {"label", "url"} for l in r["links"])
        assert "No service call matches" in ask("calls for 100%")["text"]     # a wildcard is never a match-everything
        assert not db.session.new and not db.session.dirty and not db.session.deleted
    with _as(app, w["kev"]) as ask:
        assert "can't answer questions about wages" in ask("what is my wage")["text"]
    assert counts() == before
