"""V2-006 closeout: punch list, close and reopen read their input one way and never double-post."""

from __future__ import annotations

from tests.test_core_close_punch_list_c1_fg035 import (  # noqa: F401  (fixtures and helpers)
    FOREIGN_EMAIL,
    FOREIGN_PASSWORD,
    _add_project,
    _item_events,
    _make_owner,
    _original_work,
    app,
    client,
)
from app import db
from app.models.punch_list import (
    PUNCH_LIST_STATUS_COMPLETE,
    PUNCH_LIST_STATUS_OPEN,
    ProjectPunchListItem,
    ProjectPunchListItemEvent,
)
from app.models.project import Project
from app.services.project_operating_lifecycle import OPERATING_STATE_ACTIVE, OPERATING_STATE_CLOSED


def _rows():
    db.session.expire_all()
    return ProjectPunchListItem.query.order_by(ProjectPunchListItem.id).all()


def test_punch_list_reads_ids_one_way_and_a_double_press_posts_once(app, client):
    project = _add_project("Closeout Punch")
    element = _original_work(project)
    base = f"/projects/{project.id}/punch-list"

    # An association id is plain digits. "0_1", " 1 ", Arabic-Indic one and a 40-digit number are not "1".
    for bad in ["0_1", " 1 ", "\u0661", "9" * 40, "-1", "1.0", "1e0", "+1"]:
        client.post(base, data={"description": "Trim gap", "work_source_type": "ORIGINAL_SCOPE",
                                "source_project_work_id": bad})
        assert _rows() == [], bad
    # The valid id works, and the same form pressed twice is one item with one history line.
    form = {"description": "Trim gap at the door", "work_source_type": "ORIGINAL_SCOPE",
            "source_project_work_id": str(element.id), "after_item_id": "0"}  # the form was drawn with no items
    client.post(base, data=form)
    client.post(base, data=form)  # the same form posted again (double click): one item
    (item,) = _rows()
    assert item.source_project_work_id == element.id
    assert len(_item_events(item)) == 1

    # A deliberately different item is still added.
    client.post(base, data={**form, "description": "Paint touch-up", "after_item_id": str(item.id)})
    assert len(_rows()) == 2
    # Two identical items entered on purpose, each from a freshly drawn form, are two items; a double click on
    # either of those forms is still one. A post with no form identity at all is never treated as a replay.
    fresh = {**form, "after_item_id": str(max(r.id for r in _rows()))}
    client.post(base, data=fresh)
    client.post(base, data=fresh)
    assert len(_rows()) == 3
    fresh = {**form, "after_item_id": str(max(r.id for r in _rows()))}
    client.post(base, data=fresh)
    assert len(_rows()) == 4
    assert [r.description for r in _rows()].count("Trim gap at the door") == 3
    client.post(base, data={**fresh, "after_item_id": "not-a-number"})
    client.post(base, data={**fresh, "after_item_id": "9" * 40})
    assert len(_rows()) == 4
    # The Hub page draws the form with the newest item id.
    page = client.get(f"/projects/{project.id}").get_data(as_text=True)
    assert f'name="after_item_id" value="{max(r.id for r in _rows())}"' in page
    for extra in _rows()[2:]:
        db.session.delete(ProjectPunchListItemEvent.query.filter_by(punch_list_item_id=extra.id).one())
        db.session.delete(extra)
    db.session.commit()
    assert len(_rows()) == 2

    # Edit: bad id refused with nothing changed; the same valid edit twice leaves one history line.
    edit = f"{base}/{item.id}/update"
    client.post(edit, data={**form, "source_project_work_id": "9" * 40})
    assert _rows()[0].description == "Trim gap at the door"
    edited = {**form, "description": "Trim gap fixed up", **__import__("tests.service_forms", fromlist=["x"]).punch_rev(item.id)}
    client.post(edit, data=edited)
    client.post(edit, data=edited)             # the same page pressed twice: one history line
    assert _rows()[0].description == "Trim gap fixed up"
    assert len(_item_events(item)) == 2  # created + one update

    # Complete twice (second tab): one completion event; then reopen twice: one reopen event.
    served = __import__("tests.service_forms", fromlist=["x"]).punch_rev(item.id)
    client.post(f"{base}/{item.id}/complete", data=served)
    client.post(f"{base}/{item.id}/complete", data=served)
    assert _rows()[0].status == PUNCH_LIST_STATUS_COMPLETE
    assert len(_item_events(item)) == 3
    # A stale edit form after completion is refused, not applied.
    client.post(edit, data={**form, "description": "Stale edit"})
    assert _rows()[0].description == "Trim gap fixed up"
    served = __import__("tests.service_forms", fromlist=["x"]).punch_rev(item.id)
    client.post(f"{base}/{item.id}/reopen", data=served)
    client.post(f"{base}/{item.id}/reopen", data=served)
    assert _rows()[0].status == PUNCH_LIST_STATUS_OPEN
    assert len(_item_events(item)) == 4
    # Corrected retry works after the stale refusal.
    client.post(edit, data={**form, "description": "Corrected edit", **__import__("tests.service_forms", fromlist=["x"]).punch_rev(item.id)})
    assert _rows()[0].description == "Corrected edit"


def test_punch_list_foreign_and_unknown_items_change_nothing(app, client):
    project = _add_project("Closeout Own")
    client.post(f"/projects/{project.id}/punch-list", data={"description": "Mine", "work_source_type": "OTHER"})
    (item,) = _rows()
    for bad_item in (item.id + 99, 2**40):
        assert client.post(f"/projects/{project.id}/punch-list/{bad_item}/complete").status_code in (302, 404)
    assert _rows()[0].status == PUNCH_LIST_STATUS_OPEN
    # another project's id in the path cannot reach this item
    other = _add_project("Closeout Other")
    r = client.post(f"/projects/{other.id}/punch-list/{item.id}/complete")
    assert r.status_code in (302, 404)
    assert _rows()[0].status == PUNCH_LIST_STATUS_OPEN
    assert ProjectPunchListItemEvent.query.count() == 1


def test_close_and_reopen_post_once_and_a_stale_close_is_refused(app, client):
    owner, _m = _make_owner()
    project = _add_project("Closeout Close")
    pid = project.id
    client.post(f"/projects/{pid}/punch-list", data={"description": "Last item", "work_source_type": "OTHER"})
    # Open punch needs the explicit tick; without it nothing closes.
    r = client.post(f"/projects/{pid}/close", data={**__import__("tests.service_forms", fromlist=["x"]).close_state(pid)})
    assert r.status_code == 400
    db.session.expire_all()
    assert db.session.get(Project, pid).operating_state == OPERATING_STATE_ACTIVE
    # Ticked close works; the second press (a stale tab) changes nothing.
    client.post(f"/projects/{pid}/close", data={"confirm_open_punch": "on", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)})
    client.post(f"/projects/{pid}/close", data={"confirm_open_punch": "on", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)})
    db.session.expire_all()
    assert db.session.get(Project, pid).operating_state == OPERATING_STATE_CLOSED
    from app.models.project import ProjectOperatingStateEvent
    assert ProjectOperatingStateEvent.query.filter_by(project_id=pid, event="CLOSE").count() == 1
    # A punch complete from a stale tab on the closed project is refused and the item is unchanged.
    (item,) = _rows()
    client.post(f"/projects/{pid}/punch-list/{item.id}/complete", data=__import__("tests.service_forms", fromlist=["x"]).punch_rev(item.id))
    assert _rows()[0].status == PUNCH_LIST_STATUS_OPEN
    # Reopen twice: one reopen event, active again, and the punch complete now works.
    client.post(f"/projects/{pid}/reopen", data=__import__("tests.service_forms", fromlist=["x"]).lifecycle_state(pid), )
    client.post(f"/projects/{pid}/reopen", data=__import__("tests.service_forms", fromlist=["x"]).lifecycle_state(pid), )
    db.session.expire_all()
    assert db.session.get(Project, pid).operating_state == OPERATING_STATE_ACTIVE
    assert ProjectOperatingStateEvent.query.filter_by(project_id=pid, event="REOPEN").count() == 1
    client.post(f"/projects/{pid}/punch-list/{item.id}/complete", data=__import__("tests.service_forms", fromlist=["x"]).punch_rev(item.id))
    assert _rows()[0].status == PUNCH_LIST_STATUS_COMPLETE


def test_walkthrough_accept_replays_once_and_identical_items_stay_two(app, client):
    from app.models.final_walkthrough import ProjectFinalWalkthroughItem
    from app.services.project_final_walkthrough import (
        create_walkthrough_invitation,
        resolve_walkthrough_access,
        submit_walkthrough_response,
    )

    owner, _m = _make_owner()
    project = _add_project("Closeout Walkthrough")
    element = _original_work(project)
    issue = create_walkthrough_invitation(project, owner)
    access = resolve_walkthrough_access(f"{issue.lookup_key}.{issue.secret}")
    submit_walkthrough_response(access, nothing_to_add=False, item_descriptions=["Scuff on the wall", "Scuff on the wall"])
    one, two = ProjectFinalWalkthroughItem.query.filter_by(project_id=project.id).order_by(ProjectFinalWalkthroughItem.id).all()
    path = f"/projects/{project.id}/final-walkthrough/items"
    # A bad association (40 digits, then "0_1") refuses and leaves the item pending; the corrected accept works.
    for bad in ["9" * 40, f"0_{element.id}"]:
        client.post(f"{path}/{one.id}/accept", data={"work_source_type": "ORIGINAL_SCOPE", "source_project_work_id": bad})
        assert _rows() == []
        assert db.session.get(ProjectFinalWalkthroughItem, one.id).review_status == "PENDING_REVIEW"
    ok = {"work_source_type": "ORIGINAL_SCOPE", "source_project_work_id": str(element.id)}
    client.post(f"{path}/{one.id}/accept", data=ok)
    client.post(f"{path}/{one.id}/accept", data=ok)  # replay
    assert len(_rows()) == 1
    # The second, identical item is a separate walkthrough item: accepting it makes a second punch item.
    client.post(f"{path}/{two.id}/accept", data=ok)
    client.post(f"{path}/{two.id}/accept", data=ok)
    rows = _rows()
    assert len(rows) == 2 and rows[0].description == rows[1].description
    assert {r.origin_type for r in rows} == {"CLIENT_WALKTHROUGH"}
    assert ProjectPunchListItemEvent.query.count() == 2
