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


def test_back_is_in_the_breadcrumb_row_with_a_logical_parent_fallback():
    base = (ROOT / "app/templates/base.html").read_text()
    assert "ds-crumbrow" in base and "data-back-parent" in base
    js = (ROOT / "app/static/js/back_button.js").read_text()
    assert "data-back-parent" in js and "sameOrigin" in js


def test_back_restores_view_state_and_guards_unsaved_changes_once():
    js = (ROOT / "app/static/js/back_button.js").read_text()
    for needle in ("captureView", "restoreView", "scrollTo", "beforeunload", "confirmLeave", "addEventListener(\"submit\""):
        assert needle in js


def test_design_system_is_scoped_and_can_be_switched_off():
    base = (ROOT / "app/templates/base.html").read_text()
    assert "request.args.get('ds') != '0'" in base and "DESIGN_SYSTEM_V1" in base
    for f in ("tokens", "shell", "components", "icons"):
        css = (ROOT / f"app/static/css/design-system/{f}.css").read_text()
        assert 'body[data-ds="1"]' in css


def test_unsaved_changes_guard_reads_http_method_even_with_payment_method_field():
    js = (ROOT / "app/static/js/back_button.js").read_text()
    assert 'f.getAttribute("method")' in js
    assert 'f.method' not in js
