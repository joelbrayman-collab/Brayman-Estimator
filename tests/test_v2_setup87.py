"""Interrupted training setup: nothing is lost, nothing is doubled, and the people made before the stop keep their passwords on record."""
from __future__ import annotations

import pytest
from click.testing import CliRunner

from app import create_app, db
from app.models import Client, Project
from app.models.user import User, UserMembership
from app.training import environment

pytestmark = pytest.mark.no_office_auth


@pytest.fixture
def app(monkeypatch):
    monkeypatch.delenv("TRAINING_ENVIRONMENT", raising=False)
    monkeypatch.delenv("TRAINING_ADMIN_EMAIL", raising=False)
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "SECRET_KEY": "t",
                              "WTF_CSRF_ENABLED": False, "TRAINING_ENVIRONMENT": True})
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


def _counts():
    return (User.query.count(), UserMembership.query.count(), Client.query.count(), Project.query.count())


def test_a_setup_that_stops_part_way_reports_who_was_made_and_a_rerun_completes_without_doubling(app, monkeypatch):
    real = environment._job_location_and_model

    def boom(project):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(environment, "_job_location_and_model", boom)
    with pytest.raises(environment.TrainingBuildInterrupted) as stopped:
        environment.build(app)
    made = stopped.value.created
    assert "run the same command again" in str(stopped.value)
    assert made and all(row["password"] for row in made.values())  # the passwords of the people already made are not lost
    interrupted = _counts()
    assert interrupted[0] == len(made)  # exactly those people exist: the stop rolled back anything half made

    monkeypatch.setattr(environment, "_job_location_and_model", real)
    done = environment.build(app)
    assert all(done[k]["password"] is None for k in made)  # their accounts are kept as made: no second password, no new person
    after = _counts()
    assert after[0] >= interrupted[0] and Project.query.filter_by(name=environment.JOB).count() == 1 and Client.query.filter_by(name=environment.CUSTOMER).count() == 1  # only the missing pieces were added (the practice login, the job)
    assert len({u.email for u in User.query.all()}) == after[0]
    again = environment.build(app)
    assert _counts() == after and all(r["password"] is None for k, r in again.items() if not k.startswith("_"))
    # a person made before the stop signs in with the password the stop reported
    from app.services.auth import verify_password
    first_key = next(iter(made))
    user = User.query.filter_by(email=made[first_key]["email"]).one()
    assert verify_password(user.password_hash, made[first_key]["password"])


def test_the_command_prints_the_passwords_made_before_a_stop_and_says_to_run_it_again(app, monkeypatch):
    monkeypatch.setattr(environment, "_job_location_and_model", lambda project: (_ for _ in ()).throw(RuntimeError("stopped")))
    environment.register_cli(app)
    result = CliRunner().invoke(app.cli, ["training", "build-environment"], catch_exceptions=False)
    assert result.exit_code != 0
    assert "Training-" in result.output and "run the same command again" in result.output


def test_the_four_trade_guidance_names_who_chooses_the_trades_and_the_buttons_it_names_exist(app):
    from app.services.onboarding import STEPS as ONBOARDING  # noqa: F401
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    lesson = (root / "app/training/v2_service_lessons.py").read_text()
    onboarding = (root / "app/services/onboarding.py").read_text()
    assert "platform administrator" in lesson and "platform administrator" in onboarding
    buttons = {"Add starter prices for my trades": "service_work_orders/quote_new.html", "Make calls that are due": "service_work_orders/maintenance.html",
               "Send reminder": "service_work_orders/receivables.html", "Save plan": "service_work_orders/maintenance.html"}
    for label, template in buttons.items():
        assert label in (root / "app/templates" / template).read_text(), label
    for label in ("Add starter prices for my trades", "Make calls that are due", "Send reminder"):
        assert label in lesson
    # the Why box comes before Reverse on both payment screens, and the lesson says so
    for template in ("service_work_orders/detail.html", "accounting/invoice.html"):
        page = (root / "app/templates" / template).read_text()
        assert re.search(r'name="reason"[^\n]*\n?[^\n]*>Reverse<|name="reason".*?Reverse', page, re.S)
    assert "Why box beside the duplicate first, then press Reverse" in lesson


def test_every_field_button_the_service_lessons_name_is_on_the_field_today_page():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    page = (root / "app/templates/field/today.html").read_text()
    lesson = (root / "app/training/v2_service_lessons.py").read_text()
    for label in ("Start this job", "Add time", "Add part", "Add photo", "Work done: ask customer to confirm", "Note it", "Fixed",
                  "The office sent this back"):
        assert label in page and label in lesson, label


def test_interrupted_setup_in_environment_mode_keeps_credentials_and_exception_details_private(app, monkeypatch):
    def interrupted(project):
        raise RuntimeError("synthetic-private-marker")

    monkeypatch.setattr(environment, "_job_location_and_model", interrupted)
    environment.register_cli(app)
    result = CliRunner().invoke(app.cli, ["training", "build-environment", "--passwords-from-env"], catch_exceptions=False)
    assert result.exit_code != 0 and "run the same command again" in result.output
    assert "Training-" not in result.output and "synthetic-private-marker" not in result.output
