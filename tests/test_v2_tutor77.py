"""wt3-tutor77: every Training Centre "return to" value goes through one local-path check. Valid lesson returns are
kept; external, protocol-relative, backslash, scheme, control-character and look-alike destinations fall back to the
Training Centre home. Role-specific progress, Save and exit and resume are checked for contractor, Field and supplier
trainees. Synthetic data only."""

from __future__ import annotations

import pytest
from flask import g

from app.models.training import TrainingLessonProgress, TrainingTrainee
from app.training import content as C
from app.training import practice as P
from app.training import service

from tests.test_training_centre import PW, _client, _get, _post, app  # noqa: F401

pytestmark = pytest.mark.no_office_auth

BAD = ["https://evil.example/x", "//evil.example/x", "/\\evil.example", "\\\\evil.example", "javascript:alert(1)",
       "/training/../..//evil.example", "/trainingx/lessons/a", "/training\r\nSet-Cookie: a=b", "/login", "/supplier/",
       "http:/training", "", None, "/training" + "a" * 400]


def _location(r):
    return r.headers["Location"]


@pytest.mark.parametrize("raw", BAD)
def test_the_shared_check_refuses_every_outside_destination(raw):
    assert P._safe_training_path(raw) is None
    assert P.safe_training_return(raw) == "/training"
    assert P.safe_training_return(raw, "/training/fallback") == "/training/fallback"


@pytest.mark.parametrize("raw", ["/training", "/training/", "/training/lessons/c01-sign-in?step=2", "/training/uat",
                                 "/training?x=1", "/training/lessons/c08-concrete-request?step=1#step-2"])
def test_the_shared_check_keeps_valid_training_pages(raw):
    assert P.safe_training_return(raw) == raw


def test_tutor_minimize_returns_to_the_lesson_and_never_leaves_the_site(app):  # noqa: F811
    ben = _client(app, "ben")
    _post(ben, "/training/register", data={"role": "OWNER"})
    lesson = C.lessons_for("CONTRACTOR", "OWNER")[0][1]
    here = f"/training/lessons/{lesson.key}?step=2"
    r = _post(ben, "/training/tutor", data={"minimized": "1", "back": here})
    assert r.status_code == 302 and _location(r).endswith(here)
    for raw in BAD:
        if raw is None:
            continue
        r = _post(ben, "/training/tutor", data={"minimized": "0", "back": raw})
        assert r.status_code == 302, raw
        loc = _location(r)
        assert "evil" not in loc and "javascript" not in loc and "\r" not in loc and "\n" not in loc, raw
        assert loc.endswith("/training") or loc.endswith("/training/"), (raw, loc)
    r = _post(ben, "/training/tutor", data={"minimized": "0"})  # no back at all
    assert _location(r).endswith("/training")


def test_the_sign_in_page_never_carries_an_outside_next(app):  # noqa: F811
    r = app.test_client().get("/training/signin?next=https://evil.example/")
    assert r.status_code == 200 and "evil.example" not in r.get_data(as_text=True)


@pytest.mark.parametrize("key,role", [("ben", "OWNER"), ("olivia", "OFFICE"), ("darcy", "SUPPLIER_ADMIN"),
                                      ("kevin", "FIELD")])
def test_each_role_keeps_its_own_progress_exit_and_resume(app, key, role):  # noqa: F811
    client = _client(app, key)
    _post(client, "/training/register", data={"role": role})
    trainee = TrainingTrainee.query.one()
    assert trainee.role == role
    lessons = C.lessons_for(trainee.track, trainee.role)
    assert lessons, key
    _module, lesson = lessons[0]
    assert lesson.title in _get(client, f"/training/lessons/{lesson.key}").get_data(as_text=True)
    # Next saves the step; Save and exit goes home; coming back resumes at the saved step.
    _post(client, f"/training/lessons/{lesson.key}/move", data={"step": 0, "action": "next"})
    r = _post(client, f"/training/lessons/{lesson.key}/move", data={"step": 1, "action": "exit"})
    assert r.status_code == 302 and _location(r).endswith("/training")
    row = TrainingLessonProgress.query.filter_by(trainee_id=trainee.id, lesson_key=lesson.key).one()
    assert row.step_reached == 1
    home = _get(client, "/training").get_data(as_text=True)
    assert f"/training/lessons/{lesson.key}" in home
    # Only this role's lessons are open; another pathway's lesson is refused.
    mine = {x.key for _m, x in lessons}
    foreign = next(x.key for m in C.modules() for x in m.lessons if x.key not in mine)
    assert _get(client, f"/training/lessons/{foreign}").status_code in (302, 403, 404)
    # The Tutor Minimize control returns to this lesson and no further.
    r = _post(client, "/training/tutor", data={"minimized": "1", "back": f"/training/lessons/{lesson.key}?step=1"})
    assert _location(r).endswith(f"/training/lessons/{lesson.key}?step=1")
    r = _post(client, "/training/tutor", data={"minimized": "0", "back": "//evil.example/"})
    assert "evil" not in _location(r) and _location(r).endswith("/training")


def test_the_workflow_map_back_uses_the_same_check(app):  # noqa: F811
    ben = _client(app, "ben")
    _post(ben, "/training/register", data={"role": "OWNER"})
    for raw in ("//evil.example", "https://evil.example", "/trainingx", "/training/workflow?back=/training"):
        page = _get(ben, "/training/workflow?back=" + raw).get_data(as_text=True)
        assert "evil.example" not in page and 'href="/training" data-map-back' in page, raw
    page = _get(ben, "/training/workflow?back=/training/uat").get_data(as_text=True)
    assert 'href="/training/uat" data-map-back' in page
