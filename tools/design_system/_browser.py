"""Launch a browser for design-system capture tools without touching personal Chrome.

Default: Playwright's bundled Chromium, headless, ephemeral profile (``python3 -m playwright install chromium`` once).

Opt-in only:
  - ``CHROME_PATH`` or ``CALIBRAYT_USE_SYSTEM_CHROME=1`` to drive a system browser (isolated ``--user-data-dir`` under temp).
  - ``CALIBRAYT_SUSPEND_BROWSER_AUTOMATION=1`` (or repo file ``.calibrayt-suspend-browser-automation``) exits before launch.

Never use the user's default Google Chrome profile.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_SUSPEND_FILE = _ROOT / ".calibrayt-suspend-browser-automation"

_SYSTEM_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
)


def automation_suspended() -> bool:
    flag = os.environ.get("CALIBRAYT_SUSPEND_BROWSER_AUTOMATION", "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    return _SUSPEND_FILE.is_file()


def chrome_path():
    env = (os.environ.get("CHROME_PATH") or "").strip()
    if env and os.path.exists(env):
        return env
    if os.environ.get("CALIBRAYT_USE_SYSTEM_CHROME", "").strip().lower() not in ("1", "true", "yes"):
        return None
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    for path in _SYSTEM_CANDIDATES:
        if os.path.exists(path):
            return path
    return None


def launch(playwright):
    if automation_suspended():
        raise SystemExit(
            "Browser automation suspended (CALIBRAYT_SUSPEND_BROWSER_AUTOMATION or "
            f"{_SUSPEND_FILE.name}). Remove the flag to capture screenshots."
        )
    linux_args = ["--no-sandbox"] if sys.platform.startswith("linux") else []
    common = [
        *linux_args,
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
    ]
    path = chrome_path()
    if path:
        profile = tempfile.mkdtemp(prefix="calibrayt-chrome-profile-")
        return playwright.chromium.launch(
            executable_path=path,
            headless=True,
            args=[*common, f"--user-data-dir={profile}"],
        )
    return playwright.chromium.launch(headless=True, args=common)