"""Training Centre module 21 and Field module 11 (28 Dec 2026): quoted messages and controls are real, lessons are complete,
mapped, attached, and in the right pathway only."""
from __future__ import annotations

import re
from pathlib import Path

from app.training import content as C
from tests.test_change_order_review_workflow import app, client  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


def _lessons():
    return {lesson.key: (m, lesson) for m in C.modules() for lesson in m.lessons}


def _text(lesson):
    return " ".join(f"{s.title} {s.where} {s.do} {s.expect} {s.if_wrong}" for s in lesson.steps)


def test_every_message_and_control_is_the_real_one(app):
    from app.presentation import contractor_copy as copy
    from app.services import time_entry

    lessons = _lessons()
    sup = _text(lessons["c21-supplier-sign-in"][1])
    field = _text(lessons["f05-returned-again"][1])
    page = (ROOT / "app/templates/suppliers/index.html").read_text()
    route = (ROOT / "app/routes/supplier_office.py").read_text()
    for label in ("Give Supplier Hub sign-in", "Remove sign-in"):
        assert label in page and label in sup
    assert "Supplier sign-in removed." in route and "Supplier sign-in removed" in sup
    assert copy.RESET_PASSWORD_INVALID_HEADING in sup and copy.RESET_PASSWORD_INVALID_BODY in sup
    assert time_entry.STALE_TIME_FIELD in field


def test_the_lessons_are_complete_mapped_attached_and_in_their_own_pathway(app):
    lessons = _lessons()
    endpoints = {rule.endpoint for rule in app.url_map.iter_rules()}
    from app.workflow_map import definition as D
    mapped = set(re.findall(r'"([a-z0-9\-]+)"', Path(D.__file__).read_text()))
    cases = {c.key for c in C.uat_cases()}
    for key, case, module_key in (("c21-supplier-sign-in", "uat-c21-supplier-sign-in", "c21"),
                                  ("f05-returned-again", "uat-f05-returned-again", "f05")):
        module, lesson = lessons[key]
        assert module.key == module_key and lesson.what and lesson.why and lesson.exercise and len(lesson.steps) >= 3
        for step in lesson.steps:
            assert step.title and step.where and step.do and step.expect and step.if_wrong
            assert not step.endpoint or step.endpoint in endpoints, (key, step.endpoint)
        assert key in mapped and case in cases and case in mapped
    assert "FIELD" not in C.lesson_roles(*lessons["c21-supplier-sign-in"])
    assert C.lesson_roles(*lessons["f05-returned-again"]) == ("FIELD",)


def test_the_pro_desk_retry_lesson_quotes_real_messages_and_its_buttons_open_for_a_supplier_trainee():
    from app.services import supplier_pro_desk as P

    lesson = _lessons()["s12-pro-desk-retries"][1]
    text = _text(lesson)
    route = (ROOT / "app/routes/supplier_pro_desk.py").read_text()
    assert P.REUSED_FORM in text and P.STALE_SETTINGS in text
    assert "This page was already used to load a different file. Nothing was changed." in route and \
        "This page was already used to load a different file. Nothing was changed." in text
    assert _lessons()["s12-pro-desk-retries"][0].pathway == "SUPPLIER" and "uat-s12-pro-desk-retries" in {c.key for c in C.uat_for("SUPPLIER", "PRO_DESK")}
