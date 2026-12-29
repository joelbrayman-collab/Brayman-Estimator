"""Training Centre module 20 (28 Dec 2026): every message and control a lesson quotes exists in the real service or template,
lessons are complete, mapped on the workflow map, attached and office-only."""
from __future__ import annotations

import re
from pathlib import Path

from app.services import appointments, banked_hours, organization_crew, time_entry
from app.training import content as C
from tests.test_change_order_review_workflow import app, client  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "app" / "templates"


def _lessons():
    return {lesson.key: (m, lesson) for m in C.modules() for lesson in m.lessons}


def _text(lesson):
    return " ".join(f"{s.title} {s.where} {s.do} {s.expect} {s.if_wrong}" for s in lesson.steps)


def test_every_message_a_lesson_quotes_is_the_real_one(app):
    lessons = _lessons()
    cal = _text(lessons["c20-calendar-fresh"][1])
    crew = _text(lessons["c20-crews-retired"][1])
    tb = _text(lessons["c20-time-banked-fresh"][1])
    for message, text in ((appointments.STALE_APPOINTMENT, cal), (appointments.REUSED_FORM, cal),
                          (organization_crew.STALE_CREW_RETIRED, crew),
                          (time_entry.STALE_TIME_REVIEW, tb), (time_entry.STALE_TIME_FIELD, tb),
                          (banked_hours.STALE_LEDGER.replace("{name}", "(the person's name)"), tb)):
        assert message in text, message


def test_every_control_a_lesson_names_is_on_the_real_page(app):
    page = {n: (TEMPLATES / n).read_text() for n in ("schedule/appointment_form.html", "settings/crews/detail.html",
                                                    "payroll_time/hours_policy.html", "payroll_time/banked_worker.html")}
    assert "Cancel this appointment" in page["schedule/appointment_form.html"]
    assert "Record past days" in page["settings/crews/detail.html"] and "Last day (required, before today)" in page["settings/crews/detail.html"]
    assert "Scheduled, not in use yet" in page["payroll_time/hours_policy.html"] and "In use now" in page["payroll_time/hours_policy.html"]
    assert "Record time off" in page["payroll_time/banked_worker.html"]


def test_the_lessons_are_complete_mapped_attached_and_office_only(app):
    lessons = _lessons()
    endpoints = {rule.endpoint for rule in app.url_map.iter_rules()}
    from app.workflow_map import definition as D
    mapped = set(re.findall(r'"([a-z0-9\-]+)"', Path(D.__file__).read_text()))
    cases = {c.key for c in C.uat_cases()}
    for key, case in (("c20-calendar-fresh", "uat-c20-calendar"), ("c20-crews-retired", "uat-c20-crews"),
                      ("c20-time-banked-fresh", "uat-c20-time")):
        module, lesson = lessons[key]
        assert module.key == "c20" and lesson.what and lesson.why and lesson.exercise and len(lesson.steps) >= 3
        for step in lesson.steps:
            assert step.title and step.where and step.do and step.expect and step.if_wrong
            assert not step.endpoint or step.endpoint in endpoints, (key, step.endpoint)
        assert key in mapped and case in cases and case in mapped
        assert "FIELD" not in C.lesson_roles(module, lesson)
