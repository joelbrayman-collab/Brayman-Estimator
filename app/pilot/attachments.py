"""PILOT uploads (PILOT-003 section 5). Authorized, typed, size-capped, tenant-and-user scoped.

A file is stored once under ``<PILOT_UPLOAD_ROOT>/<organization>/<id>`` with a JSON sidecar naming who uploaded it. Reading
it back checks organization AND user, so another user's or organization's attachment id yields nothing. Type is decided by
the file's own bytes, not its name or the browser's claim. A PDF's text is extracted once at upload so later turns send
text, not the whole file again; a scanned PDF or an image is sent as the file itself to the provider.
"""

import hashlib
import io
import json
import os
import re
import uuid
from typing import Any, Dict, Optional, Tuple

from flask import current_app

from pilot_core.contracts import Actor, AttachmentRef, PilotError

MAX_BYTES = 25 * 1024 * 1024
MAX_TEXT_CHARS = 60000
_ID = re.compile(r"^a[0-9a-f]{32}$")
MSG_TYPE = "That file type can't be read. Please upload a PDF or an image (PNG, JPEG or WebP)."
MSG_SIZE = "That file is larger than 25 MB. Please upload a smaller one."
MSG_EMPTY = "That file is empty."


def _root() -> str:
    root = current_app.config.get("PILOT_UPLOAD_ROOT") or os.path.join(current_app.instance_path, "pilot_uploads")
    os.makedirs(root, exist_ok=True)
    return root


def sniff(data: bytes) -> str:
    if data[:5] == b"%PDF-":
        return "application/pdf"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages[:60])
    except Exception:   # noqa: BLE001 - unreadable or protected PDFs are sent as the file itself
        return ""
    return text.strip()[:MAX_TEXT_CHARS]


def _paths(org: str, attachment_id: str) -> Tuple[str, str]:
    safe_org = re.sub(r"[^A-Za-z0-9_.-]", "_", org)
    base = os.path.join(_root(), safe_org)
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, attachment_id + ".bin"), os.path.join(base, attachment_id + ".json")


def save_upload(actor: Actor, session_id: str, filename: str, data: bytes) -> AttachmentRef:
    if not data:
        raise PilotError(MSG_EMPTY, "empty_file")
    if len(data) > MAX_BYTES:
        raise PilotError(MSG_SIZE, "file_too_large")
    media = sniff(data)
    if not media:
        raise PilotError(MSG_TYPE, "unsupported_type")
    aid = "a" + uuid.uuid4().hex
    clean = re.sub(r"[^\w .()-]", "_", os.path.basename(filename or "upload"))[:120] or "upload"
    blob, side = _paths(actor.tenant_id, aid)
    with open(blob, "wb") as fh:
        fh.write(data)
    meta = {"id": aid, "org": actor.tenant_id, "user": actor.user_id, "session": session_id, "name": clean,
            "media_type": media, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "text": _pdf_text(data) if media == "application/pdf" else ""}
    with open(side, "w", encoding="utf-8") as fh:
        json.dump(meta, fh)
    return AttachmentRef(aid, clean, media, len(data), "%s/%s" % (actor.tenant_id, aid))


def _meta(actor: Actor, attachment_id: str) -> Optional[Dict[str, Any]]:
    if not _ID.match(attachment_id or ""):
        return None
    _, side = _paths(actor.tenant_id, attachment_id)
    try:
        with open(side, encoding="utf-8") as fh:
            meta = json.load(fh)
    except (OSError, ValueError):
        return None
    if meta.get("org") != actor.tenant_id or meta.get("user") != actor.user_id:
        return None
    return meta


def get_ref(actor: Actor, session_id: str, attachment_id: str) -> Optional[AttachmentRef]:
    meta = _meta(actor, attachment_id)
    if meta is None or meta.get("session") != session_id:
        return None
    return AttachmentRef(meta["id"], meta["name"], meta["media_type"], meta["size"], "%s/%s" % (actor.tenant_id, meta["id"]))


def load(actor: Actor, ref: AttachmentRef) -> Optional[Dict[str, Any]]:
    """{name, media_type, data, text} for an attachment this actor uploaded, else None (attachment authorization)."""
    meta = _meta(actor, ref.id)
    if meta is None:
        return None
    blob, _ = _paths(actor.tenant_id, ref.id)
    try:
        with open(blob, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if hashlib.sha256(data).hexdigest() != meta["sha256"]:
        return None
    return {"name": meta["name"], "media_type": meta["media_type"], "data": data, "text": meta.get("text", "")}
