"""PILOT conversational UI — PILOT_CONTRACTS_V1 section 10 (CalibraytAI)."""

from __future__ import annotations

import json

from flask import Blueprint, Response, abort, current_app, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from pilot_core import CONTRACT_VERSION
from pilot_core.contracts import PilotError

from app.pilot import attachments
from app.pilot.runtime import actor_from_user, get_engine, get_store
from app.pilot_ui.config import pilot_ui_enabled
from app.pilot_ui.history_view import session_messages_for_ui
from app.pilot_ui.serializers import sessions_brief

pilot_bp = Blueprint("pilot_ui", __name__, url_prefix="/pilot")


def _gate():
    if not pilot_ui_enabled(current_app):
        return redirect(url_for("main.dashboard"))
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login", next=request.path))
    return None


@pilot_bp.before_request
def _before():
    if request.endpoint == "pilot_ui.pilot_asset":
        return None
    return _gate()


@pilot_bp.route("/assets/<path:name>")
def pilot_asset(name: str):
    if name not in ("pilot_ui.css", "pilot_ui.js"):
        abort(404)
    from pilot_ui_shared import asset_text

    body = asset_text(name)
    mime = "text/css" if name.endswith(".css") else "application/javascript"
    return Response(body, mimetype=mime)


def _first_name() -> str:
    if not current_user.is_authenticated:
        return ""
    display = str(getattr(current_user, "display_name", "") or "")
    parts = display.split()
    if parts:
        return parts[0]
    email = str(getattr(current_user, "email", "") or "")
    return email.split("@")[0] if email else ""


def _resolve_attachments(actor, session_id: str, attachment_ids: list) -> list:
    out = []
    for aid in attachment_ids:
        ref = attachments.get_ref(actor, session_id, str(aid))
        if ref is not None:
            out.append(ref)
    return out


@pilot_bp.route("/")
@login_required
def pilot_home():
    fn = _first_name()
    greeting = f"Hey {fn}, what's on your mind?" if fn else "Hey there, what's on your mind?"
    return render_template(
        "pilot/index.html",
        pilot_greeting=greeting,
        pilot_platform="calibrayt",
        pilot_page_title="Cal",
        pilot_placeholder="Message Cal…",
    )


@pilot_bp.route("/bootstrap")
@login_required
def pilot_bootstrap():
    actor = actor_from_user()
    rows = get_store().list_sessions(actor, limit=20)
    return jsonify(
        {
            "greeting_name": _first_name(),
            "platform": "calibrayt",
            "contract_version": CONTRACT_VERSION,
            "recent_sessions": sessions_brief(rows),
            "branding_tokens_ref": "calibrayt",
        }
    )


@pilot_bp.route("/sessions", methods=["GET"])
@login_required
def list_sessions():
    actor = actor_from_user()
    return jsonify(sessions_brief(get_store().list_sessions(actor)))


@pilot_bp.route("/sessions", methods=["POST"])
@login_required
def create_session():
    actor = actor_from_user()
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title") or "").strip()
    sid = get_store().create_session(actor, title=title)
    return jsonify({"session_id": sid})


@pilot_bp.route("/sessions/<session_id>", methods=["GET"])
@login_required
def get_session(session_id):
    actor = actor_from_user()
    store = get_store()
    row = store.get_session(actor, session_id)
    if not row:
        abort(404)
    messages = store.list_messages(actor, session_id)
    engine = get_engine(session_id=session_id)
    ui_messages = session_messages_for_ui(store, actor, session_id, engine.registry, messages)
    return jsonify({"session": row, "messages": ui_messages})


@pilot_bp.route("/sessions/<session_id>/attachments", methods=["POST"])
@login_required
def upload_attachment(session_id):
    actor = actor_from_user()
    store = get_store()
    if store.get_session(actor, session_id) is None:
        abort(404)
    files = request.files.getlist("file") or []
    f = request.files.get("file")
    if f:
        files = list(files) + [f]
    if not files:
        return jsonify({"ok": False, "error": "No file uploaded."}), 400
    out = []
    for file in files:
        try:
            ref = attachments.save_upload(actor, session_id, file.filename or "upload", file.read())
        except PilotError as exc:
            return jsonify({"ok": False, "error": str(exc), "code": exc.code}), 400
        out.append(
            {
                "id": ref.id,
                "filename": ref.filename,
                "media_type": ref.media_type,
                "size_bytes": ref.size_bytes,
                "store_ref": ref.store_ref,
            }
        )
    return jsonify(out[0] if len(out) == 1 else out)


@pilot_bp.route("/sessions/<session_id>/messages", methods=["POST"])
@login_required
def post_message(session_id):
    actor = actor_from_user()
    engine = get_engine(session_id=session_id)
    payload = request.get_json(silent=True) or {}
    text = str(payload.get("text") or "").strip()
    attachment_ids = payload.get("attachment_ids") if isinstance(payload.get("attachment_ids"), list) else []
    if not text and not attachment_ids:
        return jsonify({"ok": False, "error": "Message or attachment required."}), 400
    atts = _resolve_attachments(actor, session_id, attachment_ids)
    try:
        result = engine.run_turn(actor, session_id, text or "Please review my attachment.", atts)
    except PilotError as exc:
        return jsonify({"ok": False, "error": str(exc), "code": exc.code}), 400
    pending = result.confirmations[0] if result.confirmations else None
    verified = next((r for r in result.receipts if r.status == "verified"), None)
    return jsonify(
        {
            "ok": True,
            "reply_text": result.reply_text,
            "receipts": [r.as_dict() for r in result.receipts],
            "confirmation": (
                {
                    "tool_call_id": pending.tool_call_id,
                    "tool": pending.tool,
                    "title": pending.title,
                    "preview": dict(pending.preview),
                }
                if pending
                else None
            ),
            "notices": list(result.notices),
            "verified_receipt": verified.as_dict() if verified else None,
        }
    )


@pilot_bp.route("/sessions/<session_id>/confirmations/<tool_call_id>", methods=["POST"])
@login_required
def post_confirmation(session_id, tool_call_id):
    actor = actor_from_user()
    engine = get_engine(session_id=session_id)
    approved = bool((request.get_json(silent=True) or {}).get("approved"))
    try:
        receipt = engine.confirm(actor, session_id, tool_call_id, approved)
    except PilotError as exc:
        return jsonify({"ok": False, "error": str(exc), "code": exc.code}), 400
    return jsonify(receipt.as_dict())


@pilot_bp.route("/sessions/<session_id>/resume", methods=["POST"])
@login_required
def post_resume(session_id):
    actor = actor_from_user()
    engine = get_engine(session_id=session_id)
    try:
        result = engine.resume(actor, session_id)
    except PilotError as exc:
        return jsonify({"ok": False, "error": str(exc), "code": exc.code}), 400
    return jsonify(
        {
            "ok": True,
            "reply_text": result.reply_text,
            "receipts": [r.as_dict() for r in result.receipts],
        }
    )