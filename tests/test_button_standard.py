"""Guard for the CalibraytAI button standard (Directive: Button Design Refinement, 16 Dec 2026)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "app"
CSS = (ROOT / "static/css/design-system/buttons.css").read_text()
TEMPLATES = ROOT / "templates"
BASES = [
    "base.html", "field/base.html", "supplier/base.html", "training/base.html", "auth/layout.html",
    "signing/unavailable.html", "site_plans/base.html", "errors/500.html",
    "proposals/link_unavailable.html", "walkthrough/form.html", "walkthrough/unavailable.html",
]


def test_every_base_loads_the_button_standard():
    for b in BASES:
        assert "design-system/buttons.css" in (TEMPLATES / b).read_text(), b


def test_standard_values():
    assert "--btn-h: 32px" in CSS and "--btn-r: 5px" in CSS and "font-size: 13px" in CSS
    assert "min-height: 44px" in CSS  # touch targets


def test_no_gradients_or_shadows_on_buttons():
    assert "gradient" not in CSS
    # the only box-shadow is the keyboard focus ring (and its reset)
    shadows = re.findall(r"box-shadow:\s*([^;]+);", CSS)
    assert set(shadows) <= {"none", "var(--btn-focus)"}


def test_destructive_labels_never_primary():
    pat = re.compile(r'<button[^>]*class="[^"]*button-primary[^"]*"[^>]*>\s*(delete|remove|void|retire)\b', re.I)
    for p in TEMPLATES.rglob("*.html"):
        assert not pat.search(p.read_text()), p


def test_change_order_row_actions_classified_by_purpose():
    s = (TEMPLATES / "project_controls/change_orders/detail.html").read_text()
    assert re.search(r'class="button-destructive">Delete</button>', s)
    assert re.search(r'class="button-primary">Add Item</button>', s)
