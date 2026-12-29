"""Role-denial sweep (28 Dec 2026): every Training Centre step button a person is shown must open for that person. A button that
lands on a refusal, a login wall or the job list is a defect, so it must be hidden instead. Synthetic training company only."""
from __future__ import annotations

import re

from flask import g
from lxml import html as lx

from app.training import content as C
from tests.test_field_crew_training import _client, app  # noqa: F401

ROLE_OF = {"ben": "OWNER", "olivia": "OFFICE", "kevin": "FIELD", "liam": "FIELD", "darcy": "SUPPLIER_OWNER", "pat": "PRO_DESK"}


def _get(c, url):
    g.pop("_login_user", None)
    return c.get(url)


def _buttons(c, key):
    page = _get(c, f"/training/lessons/{key}")
    if page.status_code != 200:
        return None, page.status_code
    return lx.fromstring(page.get_data(as_text=True)).xpath("//a[@data-step-link]/@href"), 200


def test_every_step_button_shown_to_each_role_opens_for_that_role(app):
    keys = [lesson.key for m in C.modules() for lesson in m.lessons]
    seen = 0
    bad = []
    for who, role in ROLE_OF.items():
        c = _client(app, who)
        g.pop("_login_user", None)
        registration = c.post("/training/register", data={"role": role})
        assert registration.status_code in (302, 303), (who, registration.status_code)
        prior = seen
        opened = 0
        for key in keys:
            buttons, status = _buttons(c, key)
            assert status in (200, 302, 303, 404), (who, key, status)  # a lesson outside the pathway is not a server error
            if status == 200:
                opened += 1
            for url in buttons or []:
                r = _get(c, url)
                seen += 1
                if r.status_code == 302 and re.fullmatch(r"/field/projects/\d+", r.headers.get("Location", "")):
                    # the one intended redirect: Owner or Office opening Field work is asked to confirm the job first (train314/315)
                    r = _get(c, r.headers["Location"])
                if r.status_code != 200:
                    bad.append((who, role, key, url, r.status_code, r.headers.get("Location")))
        assert seen > prior, (who, role, "no step links tested")
        assert opened > 0, (who, role)
    assert seen > 50, seen  # the sweep really visited buttons
    assert not bad, bad
