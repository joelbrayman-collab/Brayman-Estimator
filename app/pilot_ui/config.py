from __future__ import annotations

import os

from flask import Flask


def is_production_host(environ=None) -> bool:
    environ = os.environ if environ is None else environ
    return (
        (environ.get("FLASK_ENV") or "").lower() == "production"
        or (environ.get("ENVIRONMENT") or "").lower() == "production"
        or "RENDER" in environ
    )


def pilot_ui_enabled(app: Flask | None = None) -> bool:
    if app is not None and app.config.get("PILOT_UI_ENABLED") is not None:
        return bool(app.config["PILOT_UI_ENABLED"])
    raw = (os.environ.get("PILOT_UI_ENABLED") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def pilot_mock_tools_enabled(app: Flask | None = None) -> bool:
    if is_production_host():
        return False
    if app is not None and app.config.get("PILOT_MOCK_TOOLS") is False:
        return False
    if app is not None and app.config.get("PILOT_MOCK_TOOLS") is True:
        return True
    raw = (os.environ.get("PILOT_MOCK_TOOLS") or "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def assert_pilot_production_safe(environ=None) -> None:
    environ = os.environ if environ is None else environ
    if not is_production_host(environ):
        return
    if pilot_mock_tools_enabled():
        raise RuntimeError("PILOT_MOCK_TOOLS cannot be enabled on Production or Render.")
    if (environ.get("PILOT_UI_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on"):
        raise RuntimeError("PILOT_UI_ENABLED cannot be enabled on Production without owner authorization.")