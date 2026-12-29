"""Punch items and the close, under two tabs. A close that acknowledged the open punch items is bound to those items and what each says;
an edit, a completion or a reopen is bound to the item as the page showed it. A page served before another tab added, changed or
finished an item cannot close the job over it or complete the revised task; a fresh page can. Synthetic. Zero skips."""
from __future__ import annotations

import threading

import pytest

from lxml import html as lx

from app import db
from app.models.project import OPERATING_STATE_ACTIVE, OPERATING_STATE_CLOSED, Project
from app.models.punch_list import PUNCH_LIST_STATUS_COMPLETE, PUNCH_LIST_STATUS_OPEN, ProjectPunchListItem
from app.services import project_punch_list as pl
from tests.test_core_close_punch_list_c1_fg035 import _add_project, _make_owner, app, client  # noqa: F401


def _items(pid):
    db.session.expire_all()
    return ProjectPunchListItem.query.filter_by(project_id=pid).order_by(ProjectPunchListItem.id).all()


def _add(client, pid, text):
    client.post(f"/projects/{pid}/punch-list", data={"description": text, "work_source_type": "OTHER"})


def _state(pid):
    db.session.expire_all()
    return db.session.get(Project, pid).operating_state


def _close_page(client, pid):
    r = client.get(f"/projects/{pid}/close")
    assert r.status_code == 200
    page = lx.fromstring(r.data)
    return {el.get("name"): el.get("value") for el in page.xpath("//form//input[@name='close_basis' or @name='confirm_open_punch' or @name='seen_cycle']")}


def _hub_forms(client, pid, item_id, kind):
    page = lx.fromstring(client.get(f"/projects/{pid}").data)
    form = page.xpath(f"//form[contains(@action,'/punch-list/{item_id}/{kind}')]")[0]
    data = {}
    for el in form.xpath(".//input[@name] | .//textarea[@name] | .//select[@name]"):
        if el.tag == "textarea":
            data[el.get("name")] = el.text_content()
        elif el.tag == "select":
            sel = el.xpath("./option[@selected]") or el.xpath("./option")
            data[el.get("name")] = sel[0].get("value") if sel else ""
        else:
            data[el.get("name")] = el.get("value") or ""
    return form.get("action"), data


def test_a_close_that_acknowledged_one_open_item_cannot_close_the_job_over_a_second_added_by_another_tab(app, client):
    _make_owner()
    pid = _add_project("Punch close").id
    _add(client, pid, "Touch up the trim")
    tab_a = _close_page(client, pid)
    assert tab_a["close_basis"] and tab_a.get("confirm_open_punch") == "1"
    _add(client, pid, "Fix the squeaky stair")                     # another tab adds a second item
    r = client.post(f"/projects/{pid}/close", data={"confirm_open_punch": "1", "close_basis": tab_a["close_basis"], "seen_cycle": tab_a["seen_cycle"]})
    assert r.status_code == 400 and b"changed after you opened this page" in r.data and _state(pid) == OPERATING_STATE_ACTIVE
    assert b'data-open-punch-count="2"' in r.data                  # the page it answers with is the fresh one
    fresh = _close_page(client, pid)
    assert fresh["close_basis"] != tab_a["close_basis"]
    client.post(f"/projects/{pid}/close", data={"confirm_open_punch": "1", "close_basis": fresh["close_basis"], "seen_cycle": fresh["seen_cycle"]})
    assert _state(pid) == OPERATING_STATE_CLOSED                    # a fresh acknowledgement still closes it


def test_a_close_acknowledged_before_an_item_was_reworded_is_refused(app, client):
    _make_owner()
    pid = _add_project("Punch reworded").id
    _add(client, pid, "Touch up the trim")
    tab_a = _close_page(client, pid)
    item = _items(pid)[0]
    act, data = _hub_forms(client, pid, item.id, "update")
    client.post(act, data={**data, "description": "Replace the cracked threshold"})
    r = client.post(f"/projects/{pid}/close", data={"confirm_open_punch": "1", "close_basis": tab_a["close_basis"], "seen_cycle": tab_a["seen_cycle"]})
    assert r.status_code == 400 and _state(pid) == OPERATING_STATE_ACTIVE


def test_a_stale_tab_cannot_complete_a_task_that_another_tab_revised_and_a_double_press_is_still_harmless(app, client):
    _make_owner()
    pid = _add_project("Punch revised").id
    _add(client, pid, "Paint the garage door")
    item = _items(pid)[0]
    complete_act, complete_form = _hub_forms(client, pid, item.id, "complete")      # tab A, served before the edit
    edit_act, edit_form = _hub_forms(client, pid, item.id, "update")
    client.post(edit_act, data={**edit_form, "description": "Paint the garage door and the side gate"})
    client.post(complete_act, data=complete_form, follow_redirects=True)
    row = _items(pid)[0]
    assert row.status == PUNCH_LIST_STATUS_OPEN and row.description == "Paint the garage door and the side gate"
    r = client.post(complete_act, data=complete_form, follow_redirects=True)
    assert b"changed after you opened this page" in r.data
    fresh_act, fresh_form = _hub_forms(client, pid, item.id, "complete")             # a fresh page completes what it shows
    client.post(fresh_act, data=fresh_form)
    client.post(fresh_act, data=fresh_form)                                          # the double press: no error, no second event
    row = _items(pid)[0]
    assert row.status == PUNCH_LIST_STATUS_COMPLETE
    assert len([e for e in row.events if e.event == "COMPLETED"]) == 1


def test_a_stale_edit_and_a_stale_reopen_are_refused_and_fresh_ones_work(app, client):
    _make_owner()
    pid = _add_project("Punch edit").id
    _add(client, pid, "Seal the window")
    item = _items(pid)[0]
    old_act, old_edit = _hub_forms(client, pid, item.id, "update")
    new_act, new_edit = _hub_forms(client, pid, item.id, "update")
    client.post(new_act, data={**new_edit, "description": "Seal both windows"})
    r = client.post(old_act, data={**old_edit, "description": "Seal the window (old words)"}, follow_redirects=True)
    assert b"changed after you opened this page" in r.data and _items(pid)[0].description == "Seal both windows"
    done_act, done = _hub_forms(client, pid, item.id, "complete")
    client.post(done_act, data=done)
    old_reopen_act, old_reopen = _hub_forms(client, pid, item.id, "reopen")           # served while Complete
    fresh_reopen_act, fresh_reopen = _hub_forms(client, pid, item.id, "reopen")
    client.post(fresh_reopen_act, data=fresh_reopen)                                  # reopened, then completed again by someone
    again_act, again = _hub_forms(client, pid, item.id, "complete")
    client.post(again_act, data=again)
    r = client.post(old_reopen_act, data={**old_reopen, "seen_revision": "stale"}, follow_redirects=True)
    assert b"changed after you opened this page" in r.data and _items(pid)[0].status == PUNCH_LIST_STATUS_COMPLETE


@pytest.fixture
def fileapp(tmp_path):
    from app import create_app
    from app.services.organizations import ensure_default_organization
    from app.services.work_structure import ensure_baseline_work_catalog

    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'punch.db'}",
                              "SECRET_KEY": "test-secret-punch106", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        ensure_default_organization()
        ensure_baseline_work_catalog()
        yield application
        db.session.remove()
        db.engine.dispose()


def test_completing_and_rewording_from_the_same_page_at_once_lets_exactly_one_win(fileapp):
    app = fileapp
    _make_owner()
    pid = _add_project("Punch race").id
    owner0 = _make_owner()[0]
    p0 = db.session.get(Project, pid)
    pl.create_punch_list_item(p0, owner0, description="Clean the site", work_source_type="OTHER", organization_id=p0.organization_id)
    item = _items(pid)[0]
    iid = item.id
    rev = pl.punch_revision(item)
    owner_id = _make_owner()[0].id
    gate = threading.Barrier(2)
    results = []

    def run(fn):
        with app.app_context():
            gate.wait()
            try:
                fn()
                results.append("ok")
            except pl.PunchListError:
                results.append("stale")

    def complete():
        p = db.session.get(Project, pid)
        pl.complete_punch_list_item(p, iid, db.session.get(__import__("app.models.user", fromlist=["User"]).User, owner_id), organization_id=p.organization_id, seen_revision=rev)

    def reword():
        p = db.session.get(Project, pid)
        pl.update_punch_list_item(p, iid, db.session.get(__import__("app.models.user", fromlist=["User"]).User, owner_id), description="Clean the site and haul the bin",
                                  work_source_type="OTHER", organization_id=p.organization_id, seen_revision=rev)
    threads = [threading.Thread(target=run, args=(f,)) for f in (complete, reword)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    row = _items(pid)[0]
    assert sorted(results) == ["ok", "stale"]
    # a completion made from the old words never lands on reworded text
    assert (row.status == PUNCH_LIST_STATUS_COMPLETE and row.description == "Clean the site") or \
           (row.status == PUNCH_LIST_STATUS_OPEN and row.description == "Clean the site and haul the bin")
