"""V2-105 FC-028: the in-app lessons name controls that really exist on the Office and Field pages (service deficiencies,
handover, holdback release and undo, four-trade day one), the Field lessons show no money, and each lesson is on the workflow map."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.training import content as C
from tests.test_change_order_review_workflow import app, client  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "app" / "templates"


def _source(*names):
    return "\n".join((TEMPLATES / n).read_text() for n in names)


OFFICE = {
    "c18-deficiencies": (("service_work_orders/detail.html",), ("Note it", "Mark fixed", "Leave as it is", "Close out", "Deficiencies")),
    "c18-holdback-release": (("accounting/invoice.html",), ("Release holdback", "Undo release", "Holdback")),
    "c18-day-one-trades": (("service_work_orders/quote_new.html", "service_work_orders/maintenance.html", "service_work_orders/receivables.html"),
                           ("Add starter prices for my trades", "Make calls that are due", "Send reminder", "Service receivables")),
    "c18-warranty-handover": (("warranty/register.html",), ("Email the handover", "Log a callback")),
    "c18-service-call": (("service_work_orders/detail.html",), ("Create invoice", "Close out")),
}
FIELD = {
    "f10-deficiencies": (("field/today.html",), ("Note it", "Fixed", "Work done")),
    "f10-service-call": (("field/today.html",), ("Start this job", "Add time", "Add part", "Add photo", "Work done")),
}


def _lessons():
    out = {}
    for module in C.modules():
        for lesson in module.lessons:
            out[lesson.key] = (module, lesson)
    return out


@pytest.mark.parametrize("table", [OFFICE, FIELD], ids=["office", "field"])
def test_every_control_a_lesson_names_is_on_the_real_page(app, table):
    lessons = _lessons()
    for key, (files, labels) in table.items():
        module, lesson = lessons[key]
        page = _source(*[f for f in files if (TEMPLATES / f).exists()] or files)
        text = " ".join(f"{s.title} {s.where} {s.do}" for s in lesson.steps)
        for label in labels:
            assert label in page, (key, label, "is not on the page")
            assert label in text, (key, label, "is not taught in the lesson")


def test_new_lessons_are_complete_mapped_and_attached(app):
    lessons = _lessons()
    endpoints = {rule.endpoint for rule in app.url_map.iter_rules()}
    from app.workflow_map import definition as D
    mapped = {str(v) for v in re.findall(r'"([a-z0-9\-]+)"', Path(D.__file__).read_text())}
    cases = {c.key for c in C.uat_cases()}
    for key in ("c18-deficiencies", "c18-holdback-release", "c18-day-one-trades", "f10-deficiencies"):
        module, lesson = lessons[key]
        assert lesson.what and lesson.why and lesson.exercise and lesson.steps
        for step in lesson.steps:
            assert step.title and step.where and step.do and step.expect and step.if_wrong
            assert not step.endpoint or step.endpoint in endpoints, (key, step.endpoint)
        assert key in mapped, key
    for key in ("uat-c18-deficiencies", "uat-c18-holdback", "uat-c18-day-one-trades", "uat-f10-deficiencies"):
        assert key in cases and key in mapped, key


def test_field_lessons_show_no_money_and_stay_on_field_pages(app):
    _m, lesson = _lessons()["f10-deficiencies"]
    assert C.lesson_roles(_m, lesson) == ("FIELD",)
    words = " ".join(f"{s.title} {s.where} {s.do} {s.expect} {s.if_wrong} {lesson.what} {lesson.why}" for s in lesson.steps).lower()
    for banned in ("$", "price", "rate", "wage", "invoice", "holdback", "pay "):
        assert banned not in words, banned
    assert all(s.app == C.APP_FIELD for s in lesson.steps)
    # Office-only lessons are not offered to the crew
    for key in ("c18-deficiencies", "c18-holdback-release", "c18-day-one-trades"):
        module, lesson = _lessons()[key]
        assert "FIELD" not in C.lesson_roles(module, lesson)
