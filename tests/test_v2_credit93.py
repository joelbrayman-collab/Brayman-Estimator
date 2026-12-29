"""Supplier credit and returns through job cost: a repeated press records once, a partial or full return is a correction that
counts once, a second tab cannot correct twice, and the supersede route is closed to those without the economics permission. Synthetic only."""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest

from app import db
from app.models import ProjectDirectCostActual
from app.services.direct_cost_actuals import actual_cost_by_class, actual_direct_cost_to_date, list_direct_cost_actuals
from app.services.monitor import assemble_monitor_v1
from tests.test_fg042_s2b_project_performance_permission import _client as _s2b_client, _project_with_cost, app as _s2b_app, people as _s2b_people  # noqa: F401
from tests.test_monitor_v1_fg023 import (  # noqa: F401,F811
    _complete_baseline, _office_user_has_project_performance, _post_actual, app, client, org_b, project)

DAY = "2026-09-02"


def _total(project):
    db.session.expire_all()
    return actual_direct_cost_to_date(project.organization_id, project.id)


def _supersede(client, project, prior, amount, note="return"):
    return client.post(f"/projects/{project.id}/direct-cost-actuals/{prior.id}/supersede",
                       data={"cost_class": "material", "amount": amount, "incurred_on": DAY, "note": note})


def test_a_repeated_press_records_one_actual_and_a_deliberate_identical_one_later_adds_a_second(client, project):
    _complete_baseline(project, number="EST-CR93A")
    for _ in range(3):  # a double tap and a second tab
        r = _post_actual(client, project.id, cost_class="material", amount="1000.00", incurred_on=DAY, note="Lumber PO-1")
        assert r.status_code == 302
    assert len(list_direct_cost_actuals(project.organization_id, project.id)) == 1 and _total(project) == D("1000.00")
    page = client.get(r.headers["Location"].split("#")[0], follow_redirects=True).get_data(as_text=True)
    assert "already recorded a moment ago" in page or "Nothing was added twice" in page
    # a different amount is a different entry, at once
    _post_actual(client, project.id, cost_class="material", amount="1000.50", incurred_on=DAY, note="Lumber PO-1")
    assert _total(project) == D("2000.50")
    for row in ProjectDirectCostActual.query.all():
        row.created_at = datetime.utcnow() - timedelta(minutes=5)
    db.session.commit()
    refused = _post_actual(client, project.id, cost_class="material", amount="1000.00", incurred_on=DAY, note="Lumber PO-1")
    assert refused.status_code == 409 and "change the note" in refused.get_data(as_text=True) and _total(project) == D("2000.50")
    _post_actual(client, project.id, cost_class="material", amount="1000.00", incurred_on=DAY, note="Lumber PO-1, second delivery")
    assert _total(project) == D("3000.50")


def test_a_partial_return_then_a_full_return_each_count_once_and_the_pl_follows_the_active_row(client, project):
    _complete_baseline(project, number="EST-CR93B")
    _post_actual(client, project.id, cost_class="material", amount="1000.00", incurred_on=DAY, note="Lumber PO-1")
    (first,) = list_direct_cost_actuals(project.organization_id, project.id)
    monitor_before = assemble_monitor_v1(project, project.organization_id)
    assert monitor_before["actual_direct_cost_to_date"] == D("1000.00")
    assert _supersede(client, project, first, "750.00", "250 of boards returned for credit").status_code == 302
    assert _total(project) == D("750.00")  # not 1000, not 1750
    assert actual_cost_by_class(project.organization_id, project.id)["material"] == D("750.00")
    after = assemble_monitor_v1(project, project.organization_id)
    assert after["actual_direct_cost_to_date"] == D("750.00") and after["actual_to_date_gm"] != monitor_before["actual_to_date_gm"]
    rows = list_direct_cost_actuals(project.organization_id, project.id)
    assert len(rows) == 2 and rows[0].amount == D("1000.00") and rows[1].supersedes_id == rows[0].id  # the history is kept
    # the rest returned: the successor is corrected again; an explicit zero is present cost, not missing cost
    assert _supersede(client, project, rows[1], "0.00", "rest returned, full credit").status_code == 302
    assert _total(project) == D("0.00") and len(list_direct_cost_actuals(project.organization_id, project.id)) == 3


def test_a_second_tab_correcting_the_same_entry_is_refused_and_nothing_changes(client, project):
    _complete_baseline(project, number="EST-CR93C")
    _post_actual(client, project.id, cost_class="material", amount="1000.00", incurred_on=DAY, note="Lumber PO-1")
    (first,) = list_direct_cost_actuals(project.organization_id, project.id)
    assert _supersede(client, project, first, "750.00").status_code == 302
    stale = _supersede(client, project, first, "500.00", "from the old page")
    assert stale.status_code == 409 and "already has a correction" in stale.get_data(as_text=True)
    assert _total(project) == D("750.00") and len(list_direct_cost_actuals(project.organization_id, project.id)) == 2


def test_a_return_cannot_make_the_cost_negative_and_a_bad_amount_changes_nothing(client, project):
    _complete_baseline(project, number="EST-CR93D")
    _post_actual(client, project.id, cost_class="material", amount="1000.00", incurred_on=DAY, note="Lumber PO-1")
    (first,) = list_direct_cost_actuals(project.organization_id, project.id)
    for bad in ("-250.00", "abc", ""):
        assert _supersede(client, project, first, bad).status_code in (400, 422)
    assert _total(project) == D("1000.00") and len(list_direct_cost_actuals(project.organization_id, project.id)) == 1


@pytest.mark.parametrize("who", ["ordinary", "field", "field_perf"])
def test_the_supersede_route_is_closed_to_those_without_the_economics_permission(_s2b_app, _s2b_people, who):
    project = _project_with_cost(_s2b_people)
    from app.services.direct_cost_actuals import create_direct_cost_actual

    row = create_direct_cost_actual(project, cost_class="material", amount="100.00", incurred_on=DAY, note="x",
                                    organization_id=project.organization_id, user_id=_s2b_people["owner"].id,
                                    actor_display_name="Owner")
    r = _s2b_client(_s2b_app, _s2b_people[who]).post(
        f"/projects/{project.id}/direct-cost-actuals/{row.id}/supersede",
        data={"cost_class": "material", "amount": "50.00", "incurred_on": DAY, "note": "x"})
    assert r.status_code in (302, 403)
    assert ProjectDirectCostActual.query.filter_by(supersedes_id=row.id).count() == 0


# ---- a durable form identity: repeats of one form never post twice, distinct forms are distinct purchases -----------------
import re as _re


def _token(client, project):
    html = client.get(f"/projects/{project.id}").get_data(as_text=True)
    tokens = _re.findall(r'name="entry_token" value="([0-9a-f]{32})"', html)
    assert tokens
    return tokens[0]


def _post_tok(client, project, token, **over):
    data = {"cost_class": "material", "amount": "500.00", "incurred_on": DAY, "note": "Invoice 1001", "entry_token": token}
    data.update(over)
    return client.post(f"/projects/{project.id}/direct-cost-actuals", data=data)


def test_the_same_form_pressed_again_after_the_window_is_still_one_entry(client, project):
    _complete_baseline(project, number="EST-CR93E")
    token = _token(client, project)
    assert _post_tok(client, project, token).status_code == 302
    for row in ProjectDirectCostActual.query.all():
        row.created_at = datetime.utcnow() - timedelta(hours=2)
    db.session.commit()
    assert _post_tok(client, project, token).status_code == 302  # a late retry of the very same form
    assert _total(project) == D("500.00") and len(list_direct_cost_actuals(project.organization_id, project.id)) == 1


def test_two_intentional_same_value_purchases_with_different_invoices_both_record_at_once(client, project):
    _complete_baseline(project, number="EST-CR93F")
    first, second = _token(client, project), _token(client, project)
    assert first != second
    _post_tok(client, project, first, note="Invoice 1001")
    _post_tok(client, project, second, note="Invoice 1002")
    _post_tok(client, project, second, note="Invoice 1002")  # and a retry of the second
    assert _total(project) == D("1000.00")
    rows = list_direct_cost_actuals(project.organization_id, project.id)
    assert sorted(r.note for r in rows) == ["Invoice 1001", "Invoice 1002"]
    # the same amount, class and date typed by hand with no form identity within seconds is still treated as a repeat
    _post_actual(client, project.id, cost_class="material", amount="500.00", incurred_on=DAY, note="Invoice 1001")
    assert _total(project) == D("1000.00")


def test_a_correction_retried_with_its_own_form_is_one_correction_and_a_stale_other_correction_is_refused(client, project):
    _complete_baseline(project, number="EST-CR93G")
    _post_tok(client, project, _token(client, project))
    (first,) = list_direct_cost_actuals(project.organization_id, project.id)
    tok = _token(client, project)
    sup = lambda amount, token: client.post(f"/projects/{project.id}/direct-cost-actuals/{first.id}/supersede", data={  # noqa: E731
        "cost_class": "material", "amount": amount, "incurred_on": DAY, "note": "return", "entry_token": token})
    assert sup("400.00", tok).status_code == 302
    assert sup("400.00", tok).status_code == 302  # the same correction form pressed again: replayed, not a 409
    assert _total(project) == D("400.00") and len(list_direct_cost_actuals(project.organization_id, project.id)) == 2
    assert sup("300.00", _token(client, project)).status_code == 409  # a different, stale correction is refused
    assert _total(project) == D("400.00")


def test_another_company_cannot_correct_or_collide_with_this_companys_entries(client, project, org_b):
    from app.models import Client, Project

    _complete_baseline(project, number="EST-CR93H")
    token = _token(client, project)
    _post_tok(client, project, token)
    (mine,) = list_direct_cost_actuals(project.organization_id, project.id)
    c = Client(name="Apex client", organization_id=org_b.id)
    db.session.add(c)
    db.session.flush()
    foreign = Project(name="Apex job", client_id=c.id, organization_id=org_b.id, status="Estimating")
    db.session.add(foreign)
    db.session.commit()
    # the same form identity on another company's job is a new entry there, not a replay of this company's
    from app.services.direct_cost_actuals import create_direct_cost_actual
    theirs = create_direct_cost_actual(foreign, cost_class="material", amount="9.00", incurred_on=DAY, note="x",
                                       organization_id=org_b.id, user_id=None, actor_display_name="Apex",
                                       provenance=f"form:{token}")
    assert theirs.id != mine.id
    # this company's office cannot correct, by id, an entry on the other company's job, nor use its own id on that job
    for pid, aid in ((foreign.id, theirs.id), (project.id, theirs.id), (foreign.id, mine.id)):
        r = client.post(f"/projects/{pid}/direct-cost-actuals/{aid}/supersede", data={
            "cost_class": "material", "amount": "1.00", "incurred_on": DAY, "note": "x", "entry_token": _token(client, project)})
        assert r.status_code in (403, 404)
    db.session.expire_all()
    assert ProjectDirectCostActual.query.filter(ProjectDirectCostActual.supersedes_id.isnot(None)).count() == 0


def test_a_material_return_is_a_correction_and_the_history_and_job_cost_stay_reconciled(client, project):
    """There is no separate supplier credit or return record: the credit is the lower corrected actual. The original stays in
    the history rows (never edited or deleted), only the active one counts, and the page marks the entry Corrected."""
    _complete_baseline(project, number="EST-CR93I")
    _post_tok(client, project, _token(client, project), amount="1200.00", note="PO-7 lumber, invoice 88")
    (first,) = list_direct_cost_actuals(project.organization_id, project.id)
    client.post(f"/projects/{project.id}/direct-cost-actuals/{first.id}/supersede", data={
        "cost_class": "material", "amount": "900.00", "incurred_on": DAY, "note": "300 returned, credit note 12",
        "entry_token": _token(client, project)})
    rows = list_direct_cost_actuals(project.organization_id, project.id)
    assert [r.amount for r in rows] == [D("1200.00"), D("900.00")] and rows[1].supersedes_id == first.id
    monitor = assemble_monitor_v1(project, project.organization_id)
    assert monitor["actual_direct_cost_to_date"] == D("900.00") == actual_cost_by_class(project.organization_id, project.id)["material"]
    html = client.get(f"/projects/{project.id}").get_data(as_text=True)
    assert "Corrected" in html and "300 returned, credit note 12" in html  # the page shows the correction; the original stays in the history rows
    assert not any(r.amount < 0 for r in rows)  # a credit never makes a negative cost row


def test_the_same_invoice_typed_again_on_a_different_form_is_refused_until_the_note_tells_them_apart(client, project):
    _complete_baseline(project, number="EST-CR95A")
    _post_tok(client, project, _token(client, project), note="Invoice 1001")
    again = _post_tok(client, project, _token(client, project), note="Invoice 1001")  # a different form, the same invoice
    assert again.status_code == 409 and _total(project) == D("500.00")
    assert _post_tok(client, project, _token(client, project), note="Invoice 1002").status_code == 302
    assert _post_tok(client, project, _token(client, project), note="").status_code == 302  # no note: nothing to compare
    assert _post_tok(client, project, _token(client, project), note="").status_code == 302
    assert _total(project) == D("2000.00")


def test_a_corrected_entry_no_longer_blocks_its_own_invoice_note(client, project):
    _complete_baseline(project, number="EST-CR95B")
    _post_tok(client, project, _token(client, project), note="Invoice 1001")
    (first,) = list_direct_cost_actuals(project.organization_id, project.id)
    _supersede(client, project, first, "300.00", "Invoice 1001 less return")
    # the original (500.00, "Invoice 1001") is superseded; re-entering it as new is not blocked by the dead row
    assert _post_tok(client, project, _token(client, project), note="Invoice 1001").status_code == 302
    assert _total(project) == D("800.00")
