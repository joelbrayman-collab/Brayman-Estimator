"""Global Back button (12 Dec 2026): every screen built on base.html carries a Back control."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_base_template_has_back_button_and_script():
    base = (ROOT / "app/templates/base.html").read_text()
    assert "data-global-back" in base
    assert "js/back_button.js" in base


def test_back_script_tracks_trail_and_collapses_same_screen_views():
    js = (ROOT / "app/static/js/back_button.js").read_text()
    assert "sessionStorage" in js
    # Month arrows / filters on one screen must not add trail entries.
    assert "same screen, different view" in js
    assert "btn.hidden = false" in js
