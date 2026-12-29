"""Training Centre step buttons (Codex train313-315, 328-330, module 20): Field trainees are on the synthetic training crew so the
Field shortcuts open, buttons to pages a trainee cannot open are not shown, the way back survives the job confirmation, and a
supplier lesson opens a request of its own kind that is still open. Synthetic only; no permission is changed."""
from __future__ import annotations

import re
from types import SimpleNamespace

from flask import g
from lxml import html as lx

from app import db
from app.models.organization_crew import OrganizationCrewMember
from app.models.supplier_portal import (
    KIND_CONCRETE, KIND_MATERIAL, SHARE_OPENED, SHARE_SENT, SHARE_WITHDRAWN, SupplierRequestShare,
)
from app.models.supplier_catalogue import ContractorSupplierAccount
from app.models.project import Project
from app.training import environment
from app.training import links as L
from tests.test_field_crew_training import _client, app  # noqa: F401


def _lesson_buttons(client, lesson):
    g.pop("_login_user", None)
    page = client.get(f"/training/lessons/{lesson}")
    assert page.status_code == 200, lesson
    return [h for h in lx.fromstring(page.get_data(as_text=True)).xpath("//a/@href") if "tc_back" in h]


def _get(client, url):
    g.pop("_login_user", None)
    return client.get(url)


def test_all_five_field_shortcuts_open_for_both_synthetic_field_trainees(app):
    for key in ("kevin", "liam"):
        c = _client(app, key)
        g.pop("_login_user", None)
        c.post("/training/register", data={"role": "FIELD"})
        opened = 0
        for lesson in ("f05-send-time", "f05-extra-work", "f06-capture"):
            for url in _lesson_buttons(c, lesson):
                r = _get(c, url)
                assert r.status_code == 200, (key, lesson, url, r.headers.get("Location"))
                opened += 1
        assert opened == 5, key


def test_training_build_is_repeatable_and_changes_no_permission(app):
    from app.models.user import UserMembership
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG

    before = sorted((m.user_id, bool(m.is_active), str(getattr(m, "field_only", ""))) for m in UserMembership.query.all())
    crews = OrganizationCrewMember.query.count()
    environment.build(app, {})
    environment.build(app, {})
    assert OrganizationCrewMember.query.count() == crews
    assert before == sorted((m.user_id, bool(m.is_active), str(getattr(m, "field_only", ""))) for m in UserMembership.query.all())
    assert ORG


def test_a_field_trainee_who_is_not_on_the_crew_gets_no_button_to_a_page_that_would_turn_them_away(app):
    c = _client(app, "kevin")
    g.pop("_login_user", None)
    c.post("/training/register", data={"role": "FIELD"})
    assert len(_lesson_buttons(c, "f06-capture")) == 2
    OrganizationCrewMember.query.delete()
    db.session.commit()
    assert _lesson_buttons(c, "f06-capture") == []
    assert _lesson_buttons(c, "f05-send-time") == []


def test_owner_keeps_the_way_back_and_the_intended_action_through_the_job_confirmation(app):
    c = _client(app, "ben")
    g.pop("_login_user", None)
    c.post("/training/register", data={"role": "OWNER"})
    for lesson, wanted, nxt, final in (("c11-capture", "capture", "capture", "/capture"),
                                       ("c11-extra-work", "extra_work", "extra_work", "/extra-work")):
        button = _lesson_buttons(c, lesson)[0]
        first = _get(c, button)
        # not confirmed yet: the job is confirmed first, and the page that asks keeps the lesson return
        if first.status_code == 302:
            page = _get(c, first.headers["Location"]).get_data(as_text=True)
            assert "data-training-return" in page and "Back to the lesson step" in page
            assert f'name="next" value="{nxt}"' in page
            g.pop("_login_user", None)
            done = c.post(first.headers["Location"].split("?")[0], data={"next": nxt})
            assert done.status_code == 302 and done.headers["Location"].endswith(final), (lesson, done.headers["Location"])
            landing = _get(c, done.headers["Location"]).get_data(as_text=True)
            assert "Back to the lesson step" in landing
        else:
            assert first.status_code == 200 and "Back to the lesson step" in first.get_data(as_text=True)
        # already confirmed: the action opens directly with the way back
        again = _get(c, button)
        assert again.status_code == 200 and "Back to the lesson step" in again.get_data(as_text=True), lesson


def _share(supplier_id, kind, status, number):
    project = Project.query.first()
    account = ContractorSupplierAccount.query.filter_by(supplier_id=supplier_id).first()
    row = SupplierRequestShare(organization_id=project.organization_id, project_id=project.id, supplier_id=supplier_id,
                               contractor_supplier_account_id=account.id, number=number, request_kind=kind,
                               source_kind="CONCRETE_REQUEST" if kind == KIND_CONCRETE else "DECK_FORM2", source_ref="x",
                               shared_json={}, status=status, sent_by_name="Synthetic")
    db.session.add(row)
    db.session.commit()
    return row


def test_supplier_lessons_open_a_request_of_their_own_kind_that_is_still_open(app):
    supplier_id = environment.build(app, {})["_facts"]["supplier_id"]
    trainee = SimpleNamespace(supplier_id=supplier_id, organization_id=None)

    def urls(lesson):
        with app.test_request_context("/"):
            return [u for items in L.links_for_lesson(lesson, trainee).values() for _l, u in items]

    assert urls("s04-material-quote") == [] and urls("s04-concrete-quote") == []
    concrete = _share(supplier_id, KIND_CONCRETE, SHARE_SENT, "R-C1")
    assert urls("s04-material-quote") == [], "only a concrete request exists: the material lesson shows no button"
    assert [f"/requests/{concrete.id}?" in u for u in urls("s04-concrete-quote")] == [True]
    concrete.status = SHARE_WITHDRAWN
    db.session.commit()
    assert urls("s04-concrete-quote") == [], "a withdrawn request is never linked (it would be a 404)"
    material = _share(supplier_id, KIND_MATERIAL, SHARE_OPENED, "R-M1")
    newer_done = _share(supplier_id, KIND_MATERIAL, "RETURNED", "R-M2")
    assert all(f"/requests/{material.id}?" in u for u in urls("s04-material-quote")), "the one still waiting for a quote comes first"
    assert newer_done.id > material.id


def test_module_20_and_21_steps_have_buttons_that_open(app):
    c = _client(app, "ben")
    g.pop("_login_user", None)
    c.post("/training/register", data={"role": "OWNER"})
    expected = {"c20-calendar-fresh": 2, "c20-crews-retired": 1, "c20-time-banked-fresh": 3, "c21-supplier-sign-in": 1}
    for lesson, count in expected.items():
        buttons = _lesson_buttons(c, lesson)
        assert len(buttons) == count, (lesson, buttons)
        for url in buttons:
            assert _get(c, url).status_code == 200, url


def test_order_steps_need_a_real_order_and_a_newer_withdrawn_request_never_hides_an_older_live_one(app):
    from app.models.supplier_portal import PO_CONFIRMED, PO_PLACED, SupplierPurchaseOrder

    supplier_id = environment.build(app, {})["_facts"]["supplier_id"]
    trainee = SimpleNamespace(supplier_id=supplier_id, organization_id=None)

    def urls(lesson):
        with app.test_request_context("/"):
            return [u for items in L.links_for_lesson(lesson, trainee).values() for _l, u in items]

    older = _share(supplier_id, KIND_CONCRETE, SHARE_SENT, "R-C1")
    newer = _share(supplier_id, KIND_CONCRETE, SHARE_WITHDRAWN, "R-C2")
    assert newer.id > older.id
    assert [f"/requests/{older.id}?" in u for u in urls("s04-concrete-quote")] == [True], "the older live request is still linked"
    # only an unpriced request, no order: no order step opens the pricing page
    for lesson in ("s05-confirm", "s06-ask-change", "s06-delivered"):
        assert urls(lesson) == [], lesson
    assert urls("s07-sku-reuse") == [] and [f"/requests/{older.id}?" in u for u in urls("s08-what-exists")] == [True]
    material = _share(supplier_id, KIND_MATERIAL, SHARE_OPENED, "R-M1")
    assert all(f"/requests/{material.id}?" in u for u in urls("s07-sku-reuse")) and urls("s07-sku-reuse")
    assert all(f"/requests/{material.id}?" in u for u in urls("s04-material-quote"))
    # a placed order: the order-confirm steps open that request; change and delivered need it confirmed
    order = SupplierPurchaseOrder(**_order_fields(material, PO_PLACED))
    db.session.add(order)
    db.session.commit()
    assert urls("s05-confirm") and all(f"/requests/{material.id}?" in u for u in urls("s05-confirm"))
    assert urls("s06-ask-change") == [] and urls("s06-delivered") == []
    order.status = PO_CONFIRMED
    db.session.commit()
    assert urls("s05-confirm") == []
    assert urls("s06-ask-change") and urls("s06-delivered")


def _order_fields(share, status):
    from decimal import Decimal

    return dict(organization_id=share.organization_id, project_id=share.project_id, supplier_id=share.supplier_id,
                share_id=share.id, number="PO-1", quote_ref="Q-1", lines_json=[], total=Decimal("0.00"),
                delivery_address="Synthetic address", status=status, placed_by_name="Synthetic")


def test_returned_again_step_2_and_supplier_sign_in_step_1_carry_a_step_link_with_the_lesson_return(app):
    kevin = _client(app, "kevin")
    g.pop("_login_user", None)
    kevin.post("/training/register", data={"role": "FIELD"})
    doc = lx.fromstring(_get(kevin, "/training/lessons/f05-returned-again?step=1").get_data(as_text=True))
    steps = doc.xpath('//li[contains(@class,"tc-step") or @data-step]') or []
    links = doc.xpath("//a[@data-step-link]/@href")
    assert len(links) == 1 and links[0].startswith("/field/time?") and "tc_back=%2Ftraining%2Flessons%2Ff05-returned-again" in links[0]
    assert "step%3D1%23step-2" in links[0], "the way back returns to this step"
    assert _get(kevin, links[0]).status_code == 200 and steps is not None
    ben = _client(app, "ben")
    g.pop("_login_user", None)
    ben.post("/training/register", data={"role": "OWNER"})
    doc = lx.fromstring(_get(ben, "/training/lessons/c21-supplier-sign-in").get_data(as_text=True))
    links = doc.xpath("//a[@data-step-link]/@href")
    assert len(links) == 1 and "/suppliers" in links[0] and "step%3D0%23step-1" in links[0]


def test_the_hours_policy_button_is_shown_to_the_owner_and_not_to_office_staff_who_would_get_a_403(app):
    from app.models.training import TrainingTrainee

    for key, role, shown in (("ben", "OWNER", True), ("olivia", "OFFICE", False)):
        c = _client(app, key)
        g.pop("_login_user", None)
        c.post("/training/register", data={"role": role})
        buttons = [h for h in _lesson_buttons(c, "c20-time-banked-fresh") if "/settings/hours-policy" in h]
        assert bool(buttons) is shown, key
        for url in buttons:
            assert _get(c, url).status_code == 200
        # the other module 20 buttons stay for both
        assert any("/time/banked-hours" in h for h in _lesson_buttons(c, "c20-time-banked-fresh")), key


def test_the_pro_desk_retry_lesson_buttons_open_for_a_supplier_trainee(app):
    darcy = _client(app, "darcy")
    g.pop("_login_user", None)
    darcy.post("/training/register", data={"role": "SUPPLIER_OWNER"})
    buttons = _lesson_buttons(darcy, "s12-pro-desk-retries")
    assert len(buttons) == 3 and [("/pro-desk/new" in b) or ("/pro-desk/prices" in b) or ("/pro-desk/settings" in b) for b in buttons] == [True] * 3
    for url in buttons:
        assert _get(darcy, url).status_code == 200, url
