#!/usr/bin/env python3
"""Verify Playwright bundled Chromium launches without system Chrome (Directive 002 visual resumption).

Exit 0 when a blank page loads. Respects .calibrayt-suspend-browser-automation unless
CALIBRAYT_CHROMIUM_SMOKE_FORCE=1 (smoke only; does not enable full capture suites).

Usage: python3 tools/design_system/smoke_chromium.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _browser  # noqa: E402


def main() -> int:
    force = os.environ.get("CALIBRAYT_CHROMIUM_SMOKE_FORCE", "").strip().lower() in ("1", "true", "yes")
    if _browser.automation_suspended() and not force:
        print("SKIP: browser automation suspended (remove .calibrayt-suspend-browser-automation after smoke with FORCE)")
        return 2
    if _browser.chrome_path():
        print("WARN: CALIBRAYT_USE_SYSTEM_CHROME or CHROME_PATH set; smoke uses system browser")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("FAIL: playwright not installed (.venv-verify: python -m playwright install chromium)")
        return 1
    with sync_playwright() as p:
        if force and _browser.automation_suspended():
            browser = p.chromium.launch(headless=True)
        else:
            browser = _browser.launch(p)
        page = browser.new_page()
        page.goto("about:blank")
        title = page.title()
        browser.close()
    print(f"OK: bundled Chromium smoke (title={title!r})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())