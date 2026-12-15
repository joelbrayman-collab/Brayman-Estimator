from __future__ import annotations

import sqlite3
import threading
import uuid
from typing import Dict, List

from flask import Flask
from flask_login import current_user

from app.pilot_ui._bootstrap_paths import *  # noqa: F403
from app.pilot_ui.config import pilot_mock_tools_enabled

from pilot_core.contracts import Actor, AttachmentRef
from pilot_core.engine import PilotEngine
from pilot_core.sqlite_store import SqliteConversationStore
from pilot_core.tools import ToolRegistry

_attach_lock = threading.Lock()
_attachments_by_session: Dict[str, Dict[str, AttachmentRef]] = {}


def _connect_factory(database_path: str):
    def connect():
        conn = sqlite3.connect(database_path, check_same_thread=False)
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    return connect


def actor_from_user() -> Actor:
    uid = str(getattr(current_user, "id", "") or "")
    display = str(getattr(current_user, "display_name", "") or getattr(current_user, "email", "") or "")
    tenant = str(getattr(current_user, "organization_id", None) or "default")
    return Actor(user_id=uid, display_name=display, tenant_id=tenant, scope_id=None)


def pilot_db_path(app: Flask) -> str:
    import os

    base = app.config.get("PILOT_SQLITE_PATH")
    if base:
        return str(base)
    inst = app.config.get("INSTANCE_PATH") or app.instance_path
    os.makedirs(inst, exist_ok=True)
    return os.path.join(inst, "pilot.sqlite3")


def get_store(app: Flask) -> SqliteConversationStore:
    ext = app.extensions.setdefault("pilot_ui", {})
    store = ext.get("store")
    if store is None:
        store = SqliteConversationStore(_connect_factory(pilot_db_path(app)))
        store.ensure_schema()
        ext["store"] = store
    return store


def _registry(app: Flask) -> ToolRegistry:
    ext = app.extensions.setdefault("pilot_ui", {})
    reg = ext.get("registry")
    if reg is not None:
        return reg
    reg = ToolRegistry()
    if pilot_mock_tools_enabled(app):
        from app.pilot_ui.demo_tools import register_demo_tools

        register_demo_tools(reg)
    else:
        from app.calibrayt_pilot.read_binding import AppCalReadService
        from app.calibrayt_pilot.read_tools import build_read_tools

        service = AppCalReadService()
        for tool in build_read_tools(service):
            reg.register(tool)
    ext["registry"] = reg
    return reg


def _provider(app: Flask, *, session_id: str = ""):
    if pilot_mock_tools_enabled(app):
        from app.pilot_ui.demo_provider import DemoPilotProvider

        ext = app.extensions.setdefault("pilot_ui", {})
        provider = ext.get("demo_provider")
        if provider is None:
            provider = DemoPilotProvider()
            ext["demo_provider"] = provider
        provider.session_id = session_id
        return provider, "demo"
    from app.pilot_ui.openai_provider import OpenAIPilotProvider

    return OpenAIPilotProvider(), "openai"


def get_engine(app: Flask, *, session_id: str = "") -> PilotEngine:
    provider, model_name = _provider(app, session_id=session_id)
    system = (
        "You are Cal, the CalibraytAI assistant. Use read tools for project facts; "
        "never claim an action succeeded without a verified receipt."
        if not pilot_mock_tools_enabled(app)
        else "You are Cal (practice demo)."
    )
    return PilotEngine(
        provider,
        get_store(app),
        _registry(app),
        model=model_name,
        system_prompt=system,
    )


def stash_attachment(session_id: str, ref: AttachmentRef) -> None:
    with _attach_lock:
        _attachments_by_session.setdefault(session_id, {})[ref.id] = ref


def pop_attachments(session_id: str, ids: List[str]) -> List[AttachmentRef]:
    with _attach_lock:
        bucket = _attachments_by_session.get(session_id) or {}
        out: List[AttachmentRef] = []
        for aid in ids:
            ref = bucket.pop(str(aid), None)
            if ref:
                out.append(ref)
        return out


def new_attachment_ref(filename: str, media_type: str, size: int) -> AttachmentRef:
    return AttachmentRef(
        id=uuid.uuid4().hex,
        filename=filename,
        media_type=media_type or "application/octet-stream",
        size_bytes=size,
        store_ref=f"upload:{uuid.uuid4().hex}",
    )