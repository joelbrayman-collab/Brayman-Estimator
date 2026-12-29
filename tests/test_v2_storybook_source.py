"""Storybook source (28 Dec 2026): the new pages tell the truth about the application and the sources stay in step, with none of the
books' photographs, screens or fonts present. No book is built here."""
from __future__ import annotations

import ast
import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs/storybook/supplier-editions/src"


def _desk_pages():
    spec = importlib.util.spec_from_file_location("desk_pages_under_test", SRC / "desk_pages.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _plain(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.replace("&amp;", "&")))


def test_the_quoted_messages_are_the_applications_own_words():
    from app.services import supplier_pro_desk as P

    D = _desk_pages()
    q = D.QUOTED
    assert q["reused"] in P.REUSED_FORM and q["stale"] == P.STALE_SETTINGS.split(" The page below")[0]
    sources = {
        "approve": ROOT / "app/templates/guided/pricing.html", "view": ROOT / "app/templates/guided/pricing.html",
        "live_pl": ROOT / "app/templates/guided/pricing.html", "corrected": ROOT / "app/routes/time_entry.py",
        "not_time": ROOT / "app/routes/operations.py", "no_texts": ROOT / "app/templates/operations/reminders.html",
        "other_file": ROOT / "app/routes/supplier_pro_desk.py", "email_for_approval": ROOT / "app/templates/estimates/version_detail.html",
    }
    for key, path in sources.items():
        text = path.read_text() if path.exists() else ""
        assert q[key] in text, (key, q[key])


def test_every_page_is_text_only_and_adds_no_figure_brand_or_economics():
    D = _desk_pages()
    pages = {
        "estimate": D.contractor_estimate_page("<FOLIO>"), "day": D.contractor_day_page("<FOLIO>"),
        "neutral": D.supplier_desk_page("<FOLIO>"),
        "bmr": D.supplier_desk_page("<FOLIO>", store="BMR Winchester", desk="the BMR Winchester Pro Desk"),
        "kbc": D.supplier_desk_page("<FOLIO>", store="KBC", desk="the KBC Pro Desk"),
    }
    for name, html in pages.items():
        assert "<img" not in html and "<FOLIO>" in html and "Acrobat" not in html, name
        assert not re.search(r"\$\s?\d|\d+\s?%|\bper hour\b", html), name
        assert "Text only: no screen shown" in html, name
        assert html.count("<div") == html.count("</div>"), name
    # the neutral and KBC pages carry no other supplier's name
    for name in ("neutral", "kbc", "estimate", "day"):
        assert not re.search(r"BMR|Elevation|Tomlinson|Winchester|Home Hardware", pages[name]), name
    assert "Start the quotation" in _plain(pages["neutral"]) and "newer settings are kept" in _plain(pages["neutral"])
    assert "BMR Winchester Pro Desk" in _plain(pages["bmr"]) and "The BMR Winchester" not in _plain(pages["kbc"])
    assert "View Estimate" in _plain(pages["estimate"]) and "Live P&L" in _plain(pages["estimate"])
    assert "original entry is kept" in _plain(pages["day"]) and "one reminder a day" in _plain(pages["day"]).lower()


def test_the_sources_parse_call_the_pages_and_list_them_in_their_contents():
    for name in ("contractor", "supplier_connection", "bmr", "kbc", "make_kbc", "desk_pages"):
        ast.parse((SRC / f"{name}.py").read_text())
    for name, call in (("contractor", "contractor_estimate_page"), ("contractor", "contractor_day_page"),
                       ("supplier_connection", "supplier_desk_page"), ("bmr", "supplier_desk_page"), ("kbc", "supplier_desk_page")):
        assert f"desk_pages.{call}(" in (SRC / f"{name}.py").read_text(), (name, call)
    for name in ("supplier_connection", "bmr", "kbc"):
        text = (SRC / f"{name}.py").read_text()
        assert 'd.add("desk",' in text and re.search(r'"desk"\)', text), name  # a page and a contents button that goes to it
    assert "Project-wide profit and loss" in (SRC / "contractor.py").read_text()


def test_kbc_is_exactly_what_make_kbc_generates_from_the_master(tmp_path):
    work = tmp_path / "src"
    shutil.copytree(SRC, work, ignore=shutil.ignore_patterns("__pycache__", "contractor-scrub"))
    (work / "kbc.py").write_text("")
    out = subprocess.run([sys.executable, "make_kbc.py"], cwd=work, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr[-500:]
    assert (work / "kbc.py").read_text() == (SRC / "kbc.py").read_text()
    assert "BMR" not in (work / "kbc.py").read_text().replace("make_kbc", "")


def test_the_missing_inputs_are_inventoried_and_the_archive_is_untouched():
    note = (ROOT / "docs/storybook/supplier-editions/MISSING-INPUTS.md").read_text()
    for needle in ("woff2", "chapters.py", "build_neutral.py", "build_store.py", "kbc/assets", "approved-logo-v1-dark-reference.png"):
        assert needle in note, needle
    archive = ROOT / "docs/storybook/editions/2026-10-18-refined"
    assert (archive / "MANIFEST.json").exists() and (archive / "README.md").exists()
