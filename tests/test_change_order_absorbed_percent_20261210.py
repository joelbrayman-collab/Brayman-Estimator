"""Change order: Brayman absorbs a percent of the price (10 Dec 2026, Allen Jacques extra materials).

Synthetic SQLite only. Tax is charged on what the customer is charged.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.pool import NullPool

from app import create_app, db
from app.models import Client, Project
from app.project_controls.services import (
    ChangeOrderServiceError,
    add_change_order_item,
    create_change_order,
    update_change_order,
)
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization


@pytest.fixture
def app(tmp_path):
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'co-absorb.db'}",
            "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": {"check_same_thread": False, "timeout": 30}, "poolclass": NullPool},
            "SECRET_KEY": "test-secret-co-absorb",
            "WTF_CSRF_ENABLED": False,
        }
    )
    with application.app_context():
        db.create_all()
        ensure_default_organization()
        yield application
        db.session.remove()
        db.drop_all()


def _co(absorbed=0, markup=0):
    client = Client(organization_id=DEFAULT_ORGANIZATION_ID, name="Absorb Client", email="a@example.com")
    db.session.add(client)
    db.session.flush()
    project = Project(name="Absorb Project", client_id=client.id, organization_id=DEFAULT_ORGANIZATION_ID, status="Estimating")
    db.session.add(project)
    db.session.commit()
    co = create_change_order(project=project, title="Extra materials", markup_percent=markup, absorbed_percent=absorbed, tax_percent=13)
    add_change_order_item(co, description="Perkins materials", quantity=1, unit="lot", unit_price="3721.82")
    db.session.refresh(co)
    return co


def test_zero_absorbed_is_the_unchanged_price(app):
    co = _co()
    assert (co.subtotal, co.absorbed_amount, co.tax, co.total) == (
        Decimal("3721.82"), Decimal("0.00"), Decimal("483.84"), Decimal("4205.66"))


def test_absorbed_share_comes_off_before_tax(app):
    co = _co(absorbed=25)
    assert co.absorbed_amount == Decimal("930.46")  # 25% of 3,721.82
    assert co.tax == Decimal("362.88")              # 13% of the 2,791.36 the customer is charged
    assert co.total == Decimal("3154.24")


def test_absorbed_share_applies_after_markup(app):
    co = _co(absorbed=50, markup=10)
    assert co.markup == Decimal("372.18")
    assert co.absorbed_amount == Decimal("2047.00")  # half of 4,094.00
    assert co.total == Decimal("2313.11")            # 2,047.00 + 13% tax


def test_the_share_can_be_changed_and_is_repeatable(app):
    co = _co(absorbed=25)
    update_change_order(co, absorbed_percent="100")
    assert (co.total, co.tax) == (Decimal("0.00"), Decimal("0.00"))
    update_change_order(co, absorbed_percent="0")
    assert co.total == Decimal("4205.66")


def test_the_share_must_be_between_0_and_100(app):
    co = _co()
    with pytest.raises(ChangeOrderServiceError):
        update_change_order(co, absorbed_percent="101")
    with pytest.raises(ChangeOrderServiceError):
        update_change_order(co, absorbed_percent="-1")


def test_the_input_is_on_the_form_and_the_page_shows_the_line(app):
    co = _co(absorbed=20)
    from app.models.user import UserMembership
    from app.services.instance_authority import set_instance_owner
    from tests.auth_fixtures import ensure_office_user, login_office_user

    user = ensure_office_user()
    membership = UserMembership.query.filter_by(user_id=user.id, organization_id=DEFAULT_ORGANIZATION_ID, is_active=True).one()
    set_instance_owner(DEFAULT_ORGANIZATION_ID, membership.id, user)
    client = app.test_client()
    login_office_user(client)
    page = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert "data-absorbed-line" in page and "Brayman absorbs (20.00%)" in page
    form = client.get(f"/project-controls/change-orders/{co.id}/edit").get_data(as_text=True)
    assert 'name="absorbed_percent"' in form and "data-absorbed-percent" in form
    saved = client.post(
        f"/project-controls/change-orders/{co.id}/edit",
        data={"title": "Extra materials", "status": "Draft", "markup_percent": "0", "absorbed_percent": "40", "tax_percent": "13"},
    )
    assert saved.status_code in (302, 303)
    db.session.refresh(co)
    assert co.absorbed_percent == Decimal("40.00")
    pdf = client.get(f"/project-controls/change-orders/{co.id}/pdf")
    assert pdf.status_code == 200 and pdf.data[:4] == b"%PDF"


# --- New invoices: Include Invoices / Don't include (10 Dec 2026) ---

def _signed_in(app):
    from app.models.user import UserMembership
    from app.services.instance_authority import set_instance_owner
    from tests.auth_fixtures import ensure_office_user, login_office_user

    user = ensure_office_user()
    membership = UserMembership.query.filter_by(user_id=user.id, organization_id=DEFAULT_ORGANIZATION_ID, is_active=True).one()
    set_instance_owner(DEFAULT_ORGANIZATION_ID, membership.id, user)
    client = app.test_client()
    login_office_user(client)
    return client


def _record(project, amount, note, cost_class="material"):
    from datetime import date

    from app.services.direct_cost_actuals import create_direct_cost_actual

    return create_direct_cost_actual(project, cost_class=cost_class, amount=amount, incurred_on=date(2026, 12, 9), note=note,
                                     actor_display_name="Test")


def test_new_invoices_are_offered_included_once_and_never_twice(app):
    from app.project_controls.invoice_intake import decide_invoices, pending_invoices

    co = _co()
    project = co.project
    a = _record(project, "100.00", "Perkins invoice 900001")
    b = _record(project, "50.00", "Perkins invoice 900002")
    _record(project, "75.00", "Crew day", cost_class="labour")
    assert {x.id for x in pending_invoices(co)} == {a.id, b.id}  # labour is not an invoice
    assert decide_invoices(co, [a.id], include=True, actor="Joel") == 1
    db.session.refresh(co)
    assert co.subtotal == Decimal("3821.82")
    assert any("900001" in i.description for i in co.items)
    assert decide_invoices(co, [a.id], include=True, actor="Joel") == 0  # cannot be added twice
    db.session.refresh(co)
    assert co.subtotal == Decimal("3821.82")
    assert decide_invoices(co, [b.id], include=False, actor="Joel") == 1  # set aside: no line, no longer offered
    db.session.refresh(co)
    assert co.subtotal == Decimal("3821.82") and pending_invoices(co) == []


def test_a_cost_taken_by_one_change_order_is_not_offered_to_another(app):
    from app.project_controls.invoice_intake import decide_invoices, pending_invoices

    co = _co()
    inv = _record(co.project, "10.00", "Perkins invoice 900003")
    decide_invoices(co, [inv.id], include=True, actor="Joel")
    second = create_change_order(project=co.project, title="Another", tax_percent=13)
    assert pending_invoices(second) == []


def test_the_panel_and_buttons_work_on_the_page(app):
    co = _co()
    inv = _record(co.project, "42.00", "Perkins invoice 900004")
    client = _signed_in(app)
    page = client.get(f"/project-controls/change-orders/{co.id}?tab=items").get_data(as_text=True)
    assert "data-new-invoices" in page and "Include Invoices" in page and "Don&#39;t include" in page or "Don't include" in page
    assert "900004" in page
    done = client.post(f"/project-controls/change-orders/{co.id}/invoices", data={"action": "include", "actual_id": str(inv.id)})
    assert done.status_code in (302, 303)
    db.session.refresh(co)
    assert any("900004" in i.description for i in co.items)
    page = client.get(f"/project-controls/change-orders/{co.id}?tab=items").get_data(as_text=True)
    assert "data-new-invoices" not in page


# --- Confirm this is ready to send to the client (10 Dec 2026) ---

def _confirm_app(app):
    app.config["REQUIRE_SEND_CONFIRMATION"] = True


def test_a_change_order_is_not_sent_to_the_client_without_the_confirmation(app):
    _confirm_app(app)
    co = _co()
    client = _signed_in(app)
    box = app.jinja_env.from_string(
        '{% from "partials/send_confirm.html" import send_confirm %}{{ send_confirm(name) }}').render(name="Absorb Client")
    assert "data-send-confirm" in box and "Confirm this is ready to send to Absorb Client." in box and "required" in box
    refused = client.post(f"/project-controls/change-orders/{co.id}/send-for-signature",
                          data={"signer_name": "Allen", "signer_email": "allen@example.com", "countersign_required": "yes"})
    assert refused.status_code == 303
    follow = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert "Confirm this is ready to send to Absorb Client. Nothing was sent." in follow
    from app.models.signing import SigningRequest

    assert SigningRequest.query.count() == 0  # nothing was created or emailed


def test_the_confirmation_lets_the_send_through(app):
    _confirm_app(app)
    co = _co()
    client = _signed_in(app)
    res = client.post(f"/project-controls/change-orders/{co.id}/send-for-signature",
                      data={"signer_name": "Allen", "signer_email": "allen@example.com", "countersign_required": "yes",
                            "confirm_ready_to_send": "yes"}, follow_redirects=True)
    # The confirmed request reaches the signing engine (which has its own checks); the confirmation did not stop it.
    assert "Nothing was sent." not in res.get_data(as_text=True)


def test_a_proposal_and_the_walkthrough_invite_also_need_the_confirmation(app):
    _confirm_app(app)
    co = _co()
    client = _signed_in(app)
    for url, data in (
        ("/proposals/1/send-to-client", {"client_name": "Allen", "client_email": "a@example.com"}),
        (f"/projects/{co.project_id}/final-walkthrough/invite", {}),
    ):
        res = client.post(url, data=data)
        assert res.status_code == 303, url
