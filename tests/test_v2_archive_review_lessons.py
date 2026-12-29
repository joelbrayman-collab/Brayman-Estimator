"""Training Centre lessons for the project Archive and the reviewer decline and retry flow (27 Dec 2026): every control or
message a lesson names is on the real page, each lesson is complete, mapped and attached, and the office roles only see them."""
from __future__ import annotations

import re
from pathlib import Path

from app.training import content as C
from tests.test_change_order_review_workflow import app, client  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "app" / "templates"


def _source(*names):
    return "\n".join((TEMPLATES / n).read_text() for n in names)


def _lessons():
    return {lesson.key: (m, lesson) for m in C.modules() for lesson in m.lessons}


def _text(lesson):
    return " ".join(f"{s.title} {s.where} {s.do} {s.expect} {s.if_wrong}" for s in lesson.steps)


NAMED = {
    "c19-project-archive": (("projects/detail.html", "documents/finder.html"),
                            ("Project Documents", "Archive", "Nothing archived yet. When a newer version is added, the old one moves here.",
                             "Download folder (zip)")),
    "c19-reviewer-retry": (("estimates/version_detail.html", "signing/ceremony.html", "guided/pricing.html"),
                           ("for approval", "Waiting on", "Nothing was approved or locked. Email it again when you want a fresh review; the old link stays closed.",
                            "voided", "ran out before it was used", "Decline", "Sign &amp; Accept", "Withdraw review request")),
}


def test_every_control_and_message_a_lesson_names_is_on_the_real_page(app):
    lessons = _lessons()
    for key, (files, labels) in NAMED.items():
        page = _source(*files)
        text = _text(lessons[key][1]).replace("Sign & Accept", "Sign &amp; Accept")
        for label in labels:
            assert label in page, (key, label, "is not on the page")
            assert label.replace("&amp;", "&") in text or label in text, (key, label, "is not taught")


def test_the_lessons_are_complete_mapped_attached_and_office_only(app):
    lessons = _lessons()
    endpoints = {rule.endpoint for rule in app.url_map.iter_rules()}
    from app.workflow_map import definition as D
    mapped = set(re.findall(r'"([a-z0-9\-]+)"', Path(D.__file__).read_text()))
    cases = {c.key for c in C.uat_cases()}
    for key, case in (("c19-project-archive", "uat-c19-archive"), ("c19-reviewer-retry", "uat-c19-reviewer-retry")):
        module, lesson = lessons[key]
        assert module.key == "c19" and lesson.what and lesson.why and lesson.exercise and len(lesson.steps) >= 4
        for step in lesson.steps:
            assert step.title and step.where and step.do and step.expect and step.if_wrong
            assert not step.endpoint or step.endpoint in endpoints, (key, step.endpoint)
        assert key in mapped and case in cases and case in mapped
        assert "FIELD" not in C.lesson_roles(module, lesson)
    assert {m.key for m in C.modules_for(C.PATHWAY_FIELD_CREW, "FIELD")}.isdisjoint({"c19"})


def test_the_archive_lesson_keeps_the_separate_documents_separate_and_says_nothing_is_moved(app):
    _m, lesson = _lessons()["c19-project-archive"]
    words = (lesson.why + " " + _text(lesson)).lower()
    for needed in ("options", "change orders", "purchase orders", "invoices", "signed documents", "nothing was moved", "r8", "r9"):
        assert needed in words, needed


def test_the_retry_lesson_says_the_old_link_never_works_and_approval_happens_once(app):
    _m, lesson = _lessons()["c19-reviewer-retry"]
    words = (lesson.why + " " + _text(lesson)).lower()
    for needed in ("old link", "already been signed", "once", "declined", "voided", "ran out", "fresh review"):
        assert needed in words, needed
