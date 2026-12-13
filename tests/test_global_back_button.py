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


def test_dirty_form_watch_survives_a_field_named_method():
    # A form with <select name="method"> makes form.method the element, not the string; calling .toLowerCase() on it threw on
    # /pricing-engine/policies/new in the 13 Dec 2026 release gate. The script must read the attribute.
    js = (ROOT / "app/static/js/back_button.js").read_text()
    assert "f.method" not in js
    assert 'f.getAttribute("method")' in js


def test_unsaved_change_guard_ignores_scripted_events():
    js = (ROOT / "app/static/js/back_button.js").read_text()
    assert js.count("e.isTrusted && formWatched") == 2


def test_back_hit_area_does_not_reach_over_the_line_above():
    # The Back control's invisible hit area extended 12px upward and covered the "Return to the wizard" note above the
    # breadcrumb row (13 Dec 2026 release gate: that link could not be clicked).
    css = (ROOT / "app/static/css/design-system/shell.css").read_text()
    line = next(l for l in css.splitlines() if ".ds-back::after" in l and "position: absolute" in l)
    assert "inset: 0 -10px;" in line
