"""Ben's Operating Guide: only the Office (contractor) pathway is linked to it, so only it may read it or write notes on it, by link or by
direct address; the guide does not tell a trainee to use real jobs in a fictional training site, and states PILOT as it is. Synthetic."""
from __future__ import annotations

import pytest
from flask import g

from app import create_app, db
from app.models.training import TrainingFeedback
from app.training import environment
from tests.test_field_crew_training import PW, _client, _get, _kevin, _post

pytestmark = pytest.mark.no_office_auth


@pytest.fixture
def app():
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "SECRET_KEY": "t",
                              "WTF_CSRF_ENABLED": False, "TRAINING_ENVIRONMENT": True,
                              "CALIBRAYTAI_HOSTED": "0", "PILOT_UI_ENABLED": True})
    with application.app_context():
        db.create_all()
        environment.build(application, PW)
        yield application
        db.session.remove()
        db.drop_all()


def _notes():
    db.session.expire_all()
    return TrainingFeedback.query.filter_by(lesson_key="ben-guide").count() if hasattr(TrainingFeedback, "lesson_key") else \
        TrainingFeedback.query.count()


def test_a_field_trainee_has_no_guide_link_and_the_direct_address_and_note_post_are_turned_away(app):
    kevin = _kevin(app)
    assert b"data-ben-guide-link" not in _get(kevin, "/training").data
    before = _notes()
    r = _get(kevin, "/training/ben-guide", follow_redirects=True)
    assert b"Operating Guide" not in r.data and b"Practical Onboarding" not in r.data and b"for the Office pathway" in r.data
    g.pop("_login_user", None)
    r = _post(kevin, "/training/ben-guide/feedback", data={"body": "A note from Field"}, follow_redirects=True)
    assert b"for the Office pathway" in r.data and _notes() == before


def test_an_office_trainee_still_reads_the_guide_and_saves_a_note(app):
    ben = _client(app, "ben")
    assert _post(ben, "/training/register", data={"role": "OWNER"}).status_code == 302
    assert b"data-ben-guide-link" in _get(ben, "/training").data
    page = _get(ben, "/training/ben-guide")
    assert page.status_code == 200 and b"Practical Onboarding" in page.data
    before = _notes()
    _post(ben, "/training/ben-guide/feedback", data={"body": "Office note"}, follow_redirects=True)
    assert _notes() == before + 1


def test_the_guide_does_not_send_a_trainee_to_real_jobs_and_states_pilot_and_field_testing_as_they_are(app):
    ben = _client(app, "ben")
    _post(ben, "/training/register", data={"role": "OWNER"})
    html = _get(ben, "/training/ben-guide").get_data(as_text=True)
    assert "on real jobs" not in html and "Production Verified" not in html
    assert "fictional" in html and "isolated test site" in html
    assert "Open PILOT" not in html and "not on any screen yet" not in html
    assert "PILOT chat is unavailable on hosted Practice." in html
    assert "use <strong>Cal</strong> in the header" in html and "Search by name or number" in html
    assert "Field-only crew never see money" in html and "Show service calls" not in html
    assert "Acceptance tests" in html and "fictional Harbour Lane job" in html
    # nothing that was there is gone
    for kept in ("What Works Today vs. Still Under Development", "Practical 5-Day Operational Adoption Checklist",
                 "Bringing Existing Active Projects Into Full Operational Use", "One-Page Daily Operating Checklist",
                 "Report a Defect or Suggest an Improvement"):
        assert kept in html


def test_the_guide_teaches_view_estimate_the_live_pl_time_corrections_and_reminders_with_real_words(app):
    from pathlib import Path

    from app.services import onboarding
    from app.services import time_entry as TE  # noqa: F401

    ben = _client(app, "ben")
    _post(ben, "/training/register", data={"role": "OWNER"})
    html = _get(ben, "/training/ben-guide").get_data(as_text=True)
    root = Path(__file__).resolve().parents[1]
    route = (root / "app/routes/time_entry.py").read_text()
    rem = (root / "app/routes/operations.py").read_text()
    pricing = (root / "app/templates/guided/pricing.html").read_text()
    for needle in ("View Estimate", "Live P&amp;L", "Approved time corrected. The original entry is kept.",
                   "Not reminder time", "Texts not switched on", "for approval"):
        assert needle in html, needle
    assert "data-view-estimate" in pricing and 'target="_blank"' in pricing and "Live P&L" in pricing
    assert "Approved time corrected. The original entry is kept." in route and "Not reminder time" in rem
    assert "/operations/reminders" in html and "/time/new" in html and "no reset button" in html
    steps = {s.key: s for s in onboarding.STEPS}
    assert "View Estimate" in steps["estimate"].how and "Live P&L" in steps["estimate"].how
    assert "correct an approved one" in steps["working_day"].how and "/operations/reminders" in steps["working_day"].how
    # every lesson link in the guide opens for the Owner trainee
    import re
    assert "View Project P&amp;L" in html and "Send Reminder" in html and "/training/lessons/" in html
    for key in set(re.findall(r"/training/lessons/([\w-]+)", html)):
        assert _get(ben, f"/training/lessons/{key}").status_code == 200, key
    # Field never reads the guide or sees its link
    kevin = _client(app, "kevin")
    _post(kevin, "/training/register", data={"role": "FIELD"})
    assert b"data-ben-guide-link" not in _get(kevin, "/training").data
    assert b"View Estimate" not in _get(kevin, "/training/ben-guide", follow_redirects=True).data


def test_help_on_the_changed_screens_names_the_real_controls_and_office_pilot_entry_point(app):
    from pathlib import Path

    from app.presentation import help_content as H

    root = Path(__file__).resolve().parents[1]
    review = H.office_topic("time_review")
    assert "Return an entry with a reason" in review.do and "the original is kept as Replaced" in review.do
    assert "View Estimate" in H.office_topic("estimating").do
    assert "evening list" in H.field_topic("today").do
    # the help must not repeat the section heading: the page test relies on the heading vanishing when done
    assert "Before you finish today" not in H.field_topic("today").do
    # the controls the help names exist on the real screens
    assert "Before you finish today" in (root / "app/templates/field/today.html").read_text()
    assert "data-view-estimate" in (root / "app/templates/guided/pricing.html").read_text()
    assert "View Project P&L" in H.office_topic("estimating").do
    assert "detailed estimate" in H.office_topic("estimating").do
    assert "Open PILOT" in _get(_client(app, "ben"), "/").get_data(as_text=True)
    # Field never sees the office money cards
    kevin = _client(app, "kevin")
    _post(kevin, "/training/register", data={"role": "FIELD"})
    today = _get(kevin, "/field/today", follow_redirects=True).get_data(as_text=True)
    assert "Live P&amp;L" not in today and "View Estimate" not in today
