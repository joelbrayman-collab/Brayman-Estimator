"""Launch Chromium for the design-system tools on Mac and Linux without editing paths.

Order: CHROME_PATH environment variable; Google Chrome or Chromium found on PATH or in the usual Mac/Linux install
locations; otherwise Playwright's own Chromium (run `python3 -m playwright install chromium` once).
"""
import os
import shutil
import sys

_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser",
)


def chrome_path():
    env = os.environ.get("CHROME_PATH")
    if env and os.path.exists(env):
        return env
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    for path in _CANDIDATES:
        if os.path.exists(path):
            return path
    return None


def launch(playwright):
    args = ["--no-sandbox"] if sys.platform.startswith("linux") else []
    path = chrome_path()
    if path:
        return playwright.chromium.launch(executable_path=path, args=args)
    return playwright.chromium.launch(args=args)
