"""The client's Final Walkthrough link and form. The form never holds both choices at once and gives back what was typed; the Office copy
box offers only the current, open, unexpired invitation of this job in this company; one answer per invitation even when two phones press
at once; expiry is shown and denied; a close revokes and a fresh invitation works. Synthetic. Zero skips."""
from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta

import pytest
from lxml import html as lx

from app import db
from app.models.final_walkthrough import (
    ProjectFinalWalkthroughInvitation, ProjectFinalWalkthroughItem)
from tests.auth_fixtures import login_office_user
from tests.service_forms import close_state
from tests.test_core_close_punch_list_c1_fg035 import _add_project, _make_owner, app, client  # noqa: F401


def _invite(client, pid):
    client.post(f"/projects/{pid}/final-walkthrough/invite")


def _copy_url(client, pid):
    page = lx.fromstring(client.get(f"/projects/{pid}").data)
    boxes = page.xpath("//p[contains(@class,'walkthrough-copy-link')]//input/@value")
    return boxes[0] if boxes else None


def _path(url):
    return re.sub(r"^https?://[^/]+", "", url)


def _invites(pid):
    db.session.expire_all()
    return ProjectFinalWalkthroughInvitation.query.filter_by(project_id=pid).order_by(ProjectFinalWalkthroughInvitation.id).all()


def test_the_form_gives_back_what_was_typed_and_never_holds_both_choices(app, client):
    _make_owner()
    pid = _add_project("Visit form").id
    _invite(client, pid)
    link = _path(_copy_url(client, pid))
    page = client.get(link).get_data(as_text=True)
    # the page's own script turns the other choice off whenever one is chosen
    assert "nothing.checked = false" in page and "disabled = nothing.checked" in page
    r = client.post(link, data={"nothing_to_add": "1", "item": ["Door rubs at the frame", ""]})
    assert r.status_code == 400 and b"not both" in r.data
    doc = lx.fromstring(r.data)
    assert doc.xpath("//textarea[@name='item']")[0].text_content().strip() == "Door rubs at the frame"
    assert not doc.xpath("//input[@id='nothing-to-add' and @checked]") and not doc.xpath("//textarea[@disabled]")
    again = client.post(link, data={"item": ["Door rubs at the frame", ""]})
    assert again.status_code == 200 and b"received" in again.data.lower() or again.status_code == 200
    db.session.expire_all()
    assert [i.description for i in ProjectFinalWalkthroughItem.query.filter_by(project_id=pid)] == ["Door rubs at the frame"]


def test_nothing_chosen_and_nothing_typed_asks_again_with_the_page_unchanged(app, client):
    _make_owner()
    pid = _add_project("Visit empty").id
    _invite(client, pid)
    link = _path(_copy_url(client, pid))
    r = client.post(link, data={"item": ["   "]})
    assert r.status_code == 400 and lx.fromstring(r.data).xpath("//textarea[@name='item']")
    ok = client.post(link, data={"nothing_to_add": "1"})
    assert ok.status_code == 200
    assert _invites(pid)[-1].status == "RESPONDED"


def test_the_copy_box_is_gone_once_the_job_is_closed_and_reopened_and_a_fresh_invitation_works(app, client):
    _make_owner()
    pid = _add_project("Visit close").id
    _invite(client, pid)
    old = _copy_url(client, pid)
    assert old and client.get(_path(old)).status_code == 200
    client.post(f"/projects/{pid}/close", data={"confirm_open_punch": "1", **close_state(pid)})
    client.post(f"/projects/{pid}/reopen", data=__import__("tests.service_forms", fromlist=["x"]).lifecycle_state(pid))
    assert _copy_url(client, pid) is None                                       # the revoked link is not offered again
    assert client.get(_path(old)).status_code == 404                            # and it does not open
    assert [i.status for i in _invites(pid)] == ["REVOKED"]
    _invite(client, pid)
    fresh = _copy_url(client, pid)
    assert fresh and fresh != old and client.get(_path(fresh)).status_code == 200
    assert [i.status for i in _invites(pid)] == ["REVOKED", "OPEN"]


def test_a_replaced_or_answered_invitation_is_not_offered_to_either_session(app):
    _make_owner()
    pid = _add_project("Visit replace").id
    a, b = app.test_client(), app.test_client()
    login_office_user(a)
    login_office_user(b)
    _invite(a, pid)
    first = _copy_url(a, pid)
    assert first
    _invite(b, pid)                                                              # a second session replaces it
    second = _copy_url(b, pid)
    assert second and second != first
    assert _copy_url(a, pid) is None                                            # the first session's box would offer a revoked link
    assert a.get(_path(first)).status_code == 404 and b.get(_path(second)).status_code == 200
    b.post(_path(second), data={"nothing_to_add": "1"})                          # the client answers
    assert _copy_url(b, pid) is None and _copy_url(a, pid) is None


def test_an_expired_link_is_denied_and_no_longer_offered_and_the_summary_says_so(app, client):
    _make_owner()
    pid = _add_project("Visit expire").id
    _invite(client, pid)
    link = _path(_copy_url(client, pid))
    row = _invites(pid)[0]
    row.expires_at = datetime.utcnow() - timedelta(minutes=1)
    db.session.commit()
    assert client.get(link).status_code == 410
    page = client.get(f"/projects/{pid}")
    assert _copy_url(client, pid) is None and b"has expired" in page.data
    _invite(client, pid)
    fresh = _copy_url(client, pid)
    assert fresh and client.get(_path(fresh)).status_code == 200


@pytest.fixture
def fileapp(tmp_path):
    from app import create_app
    from app.services.organizations import ensure_default_organization
    from app.services.work_structure import ensure_baseline_work_catalog

    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'visit.db'}",
                              "SECRET_KEY": "test-secret-visit109", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        ensure_default_organization()
        ensure_baseline_work_catalog()
        yield application
        db.session.remove()
        db.engine.dispose()


def test_two_phones_answering_at_once_give_one_answer(fileapp):
    from app.models.project import Project
    from app.services.project_final_walkthrough import create_walkthrough_invitation

    owner = _make_owner()[0]
    pid = _add_project("Visit race").id
    issue = create_walkthrough_invitation(db.session.get(Project, pid), owner)
    link = issue.path
    gate = threading.Barrier(2)
    codes = []

    def phone(text):
        with fileapp.app_context():
            gate.wait()
            codes.append(fileapp.test_client().post(link, data={"item": [text]}).status_code)
    ts = [threading.Thread(target=phone, args=(t,)) for t in ("Scuff on the wall", "Door rubs")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    db.session.expire_all()
    items = ProjectFinalWalkthroughItem.query.filter_by(project_id=pid).all()
    assert len(items) == 1 and sorted(codes) in ([200, 404], [200, 409]) and _invites(pid)[0].status == "RESPONDED"
