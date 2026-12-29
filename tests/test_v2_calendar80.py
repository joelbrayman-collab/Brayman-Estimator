"""wt3-calendar80: the month calendar keeps the selected month under its heading through load and resize, and leaves a
deliberate wheel, key or touch scroll alone. Real Chrome at desktop and phone sizes against the synthetic calendar office
(tests/calendar_months_browser.mjs); no network, synthetic data only. A missing browser fails the test, it is never skipped."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from tests.browser_process import run_node_browser_test

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tests" / "calendar_months_browser.mjs"
SOURCE = (ROOT / "app" / "static" / "js" / "calendar-months.js").read_text()
TEMPLATE = (ROOT / "app" / "templates" / "schedule" / "company.html").read_text()


def test_the_month_view_holds_its_month_in_a_real_browser_desktop_and_mobile():
    node = shutil.which("node")
    assert node, "Node is needed for the real-browser calendar check"
    done = run_node_browser_test([node, "--test", "--test-reporter=tap", str(SCRIPT)], cwd=str(ROOT), timeout=420,
                                 env={**os.environ, "CALENDAR_MONTHS_PORT": "5793", "CALENDAR_TEST_PYTHON": sys.executable})
    assert done.returncode == 0, (done.stdout or "")[-4000:] + (done.stderr or "")[-1500:]
    assert "# fail 0" in done.stdout and "# pass 5" in done.stdout, done.stdout[-1500:]


def test_the_script_places_again_on_every_size_change_and_only_a_deliberate_scroll_stops_it():
    for needed in ("relayout", '"resize"', "orientationchange", "visualViewport", "ResizeObserver", "data-moved",
                   '"wheel"', '"touchstart"', '"pointerdown"', '"keydown"', "document.fonts"):
        assert needed in SOURCE, needed
    assert "months-3" in TEMPLATE  # a new version so a cached copy of the old script is not used
