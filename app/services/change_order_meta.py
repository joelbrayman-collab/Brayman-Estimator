"""Per-Change-Order audit history, receipts/invoices inclusion toggle, and PDF attachment helper.

Zero schema migrations: stores per-CO metadata (include_receipts_and_invoices flag and
append-only before/after edit history) atomically under instance/change_order_meta/<org>/co_<id>.json
(or in-memory keyed by SQLAlchemy engine for :memory: test databases).
"""

from __future__ import annotations

import io
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from flask import current_app

from app import db

_ORG_SAFE_RE = re.compile(r"^[A-Za-z0-9._-]{1,50}$")
_MEMORY_STORE: dict[tuple[int, str, int], dict[str, Any]] = {}
_MEMORY_FILES: dict[tuple[int, str, int, str], bytes] = {}

MAX_EXTRA_PDFS = 5
MAX_EXTRA_PDF_BYTES = 10 * 1024 * 1024
# Photos and screenshots (Joel, 19 Dec 2026): taken as they are and made into a small PDF page here, so a phone photo
# of a door is a few hundred KB in the customer package instead of a 15 MB PDF.
MAX_EXTRA_IMAGE_BYTES = 40 * 1024 * 1024
IMAGE_MAX_LONG_EDGE_PX = 1800
IMAGE_JPEG_QUALITY = 78


@dataclass(frozen=True)
class SupportingAttachment:
    source_kind: str  # "document" | "field_receipt"
    label: str
    filename: str
    media_type: str
    sha256: str
    data: bytes


def _is_memory_db() -> bool:
    uri = str(current_app.config.get("SQLALCHEMY_DATABASE_URI") or "")
    return ":memory:" in uri and not current_app.config.get("CHANGE_ORDER_META_ROOT")


def _safe_org(org_id: str) -> str:
    raw = str(org_id or "default").strip()
    if _ORG_SAFE_RE.fullmatch(raw) and raw not in {".", ".."}:
        return raw
    return re.sub(r"[^A-Za-z0-9._-]", "_", raw)[:50] or "default"


def _meta_path(organization_id: str, change_order_id: int) -> Path:
    root_cfg = current_app.config.get("CHANGE_ORDER_META_ROOT")
    root = Path(root_cfg) if root_cfg else Path(current_app.instance_path) / "change_order_meta"
    return root / _safe_org(organization_id) / f"co_{int(change_order_id)}.json"


def _default_meta() -> dict[str, Any]:
    return {
        "include_receipts_and_invoices": False,
        "history": [],
        "attachments": [],
        "review_hold": None,
    }


def _read_meta(organization_id: str, change_order_id: int) -> dict[str, Any]:
    if _is_memory_db():
        key = (id(db.engine), str(organization_id), int(change_order_id))
        stored = _MEMORY_STORE.get(key)
        if stored is None:
            return _default_meta()
        return json.loads(json.dumps(stored))

    path = _meta_path(organization_id, change_order_id)
    if not path.is_file():
        return _default_meta()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _default_meta()
        return {
            "include_receipts_and_invoices": bool(data.get("include_receipts_and_invoices", False)),
            "history": list(data.get("history") or []),
            "attachments": list(data.get("attachments") or []),
            "review_hold": data.get("review_hold") if isinstance(data.get("review_hold"), dict) else None,
        }
    except Exception:
        current_app.logger.warning("Could not read CO metadata file %s", path, exc_info=True)
        return _default_meta()


def _write_meta(organization_id: str, change_order_id: int, data: dict[str, Any]) -> None:
    payload = {
        "include_receipts_and_invoices": bool(data.get("include_receipts_and_invoices", False)),
        "history": list(data.get("history") or []),
        "attachments": list(data.get("attachments") or []),
        "review_hold": data.get("review_hold") if isinstance(data.get("review_hold"), dict) else None,
    }
    if _is_memory_db():
        key = (id(db.engine), str(organization_id), int(change_order_id))
        _MEMORY_STORE[key] = json.loads(json.dumps(payload))
        return

    path = _meta_path(organization_id, change_order_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".co-meta-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


# ---- Extra PDFs attached to one change order (Joel, 18 Dec 2026): e.g. a window description. ----
# Zero migration: the file lives beside the CO's metadata file and is appended to the CO PDF, so it is part of
# what CaliSIGN freezes and the customer signs.

class ExtraPdfError(ValueError):
    pass


def _extra_dir(organization_id: str, change_order_id: int) -> Path:
    return _meta_path(organization_id, change_order_id).parent / f"co_{int(change_order_id)}_files"


def list_extra_pdfs(change_order) -> list[dict[str, Any]]:
    if change_order is None or change_order.id is None:
        return []
    return list(_read_meta(change_order.organization_id, change_order.id).get("attachments") or [])


def extra_pdf_bytes(change_order, attachment_id: str) -> Optional[bytes]:
    if not re.fullmatch(r"[0-9a-f]{32}", str(attachment_id or "")):
        return None
    if not any(a.get("id") == attachment_id for a in list_extra_pdfs(change_order)):
        return None
    if _is_memory_db():
        return _MEMORY_FILES.get((id(db.engine), str(change_order.organization_id), int(change_order.id), attachment_id))
    path = _extra_dir(change_order.organization_id, change_order.id) / f"{attachment_id}.pdf"
    return path.read_bytes() if path.is_file() else None


def _looks_like_image(data: bytes) -> bool:
    return bool(data) and (data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff")
                          or (data[:4] == b"RIFF" and data[8:12] == b"WEBP"))


def image_to_pdf_bytes(data: bytes, title: str) -> bytes:
    """One small Letter page holding the picture: rotated upright, shrunk to 1800 px, recompressed as JPEG."""
    from PIL import Image, ImageOps
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.units import inch
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas

    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            flat = Image.new("RGB", img.size, (255, 255, 255))
            flat.paste(img, mask=img.split()[-1])
            img = flat
        else:
            img = img.convert("RGB")
        img.thumbnail((IMAGE_MAX_LONG_EDGE_PX, IMAGE_MAX_LONG_EDGE_PX))
    except Exception as exc:
        raise ExtraPdfError("That picture could not be read. Please try a PNG or JPEG.") from exc
    jpeg = io.BytesIO()
    img.save(jpeg, "JPEG", quality=IMAGE_JPEG_QUALITY, optimize=True)
    jpeg.seek(0)
    page_w, page_h = letter
    margin = 0.6 * inch
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=letter)
    c.setFont("Helvetica", 9)
    c.setFillColor(colors.HexColor("#555555"))
    c.drawString(margin, page_h - 0.5 * inch, (title or "Picture")[:110])
    c.setStrokeColor(colors.HexColor("#c79a2b"))
    c.setLineWidth(1.0)
    c.line(margin, page_h - 0.58 * inch, page_w - margin, page_h - 0.58 * inch)
    reader = ImageReader(jpeg)
    iw, ih = reader.getSize()
    max_w, max_h = page_w - 2 * margin, page_h - 1.5 * inch
    scale = min(max_w / max(iw, 1), max_h / max(ih, 1))
    dw, dh = iw * scale, ih * scale
    c.drawImage(reader, (page_w - dw) / 2, page_h - 0.8 * inch - dh, width=dw, height=dh)
    c.showPage()
    c.save()
    return buf.getvalue()


def add_extra_pdf(change_order, *, filename: str, data: bytes, actor: str) -> dict[str, Any]:
    import hashlib
    import uuid

    from pypdf import PdfReader

    if data and not data.startswith(b"%PDF") and _looks_like_image(data):
        if len(data) > MAX_EXTRA_IMAGE_BYTES:
            raise ExtraPdfError("That picture is larger than 40 MB. Please use a smaller one.")
        stem = re.sub(r"\.(png|jpe?g|webp)$", "", (filename or "picture").rsplit("/", 1)[-1], flags=re.I) or "picture"
        data = image_to_pdf_bytes(data, stem)
        filename = f"{stem}.pdf"
    if not data or not data.startswith(b"%PDF"):
        raise ExtraPdfError("That file is not a PDF or a picture. Please choose a PDF, PNG or JPEG.")
    if len(data) > MAX_EXTRA_PDF_BYTES:
        raise ExtraPdfError("That PDF is larger than 10 MB. Please use a smaller file.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtraPdfError("That PDF is password-protected. Please remove the password and try again.")
        pages = len(reader.pages)
    except ExtraPdfError:
        raise
    except Exception as exc:
        raise ExtraPdfError("That PDF could not be read. Please check the file and try again.") from exc
    if pages < 1:
        raise ExtraPdfError("That PDF has no pages.")
    meta = _read_meta(change_order.organization_id, change_order.id)
    if len(meta["attachments"]) >= MAX_EXTRA_PDFS:
        raise ExtraPdfError(f"A change order can carry up to {MAX_EXTRA_PDFS} attached PDFs.")
    clean = re.sub(r"[^A-Za-z0-9 ._()-]", "_", (filename or "attachment.pdf").rsplit("/", 1)[-1])[:120] or "attachment.pdf"
    if not clean.lower().endswith(".pdf"):
        clean += ".pdf"
    att_id = uuid.uuid4().hex
    entry = {"id": att_id, "filename": clean, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
             "pages": pages, "added_by": (actor or "Unknown").strip() or "Unknown",
             "added_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")}
    if _is_memory_db():
        _MEMORY_FILES[(id(db.engine), str(change_order.organization_id), int(change_order.id), att_id)] = data
    else:
        folder = _extra_dir(change_order.organization_id, change_order.id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{att_id}.pdf").write_bytes(data)
    meta["attachments"].append(entry)
    _write_meta(change_order.organization_id, change_order.id, meta)
    record_change_order_history(change_order, actor=actor, action="attach_pdf",
                                summary=f"Attached PDF '{clean}' ({pages} page{'s' if pages != 1 else ''}) to the customer package",
                                changes=[{"field": "Attached PDF", "before": "", "after": clean}])
    return entry


def remove_extra_pdf(change_order, attachment_id: str, *, actor: str) -> bool:
    meta = _read_meta(change_order.organization_id, change_order.id)
    keep = [a for a in meta["attachments"] if a.get("id") != attachment_id]
    if len(keep) == len(meta["attachments"]):
        return False
    gone = next(a for a in meta["attachments"] if a.get("id") == attachment_id)
    meta["attachments"] = keep
    _write_meta(change_order.organization_id, change_order.id, meta)
    if _is_memory_db():
        _MEMORY_FILES.pop((id(db.engine), str(change_order.organization_id), int(change_order.id), attachment_id), None)
    else:
        try:
            (_extra_dir(change_order.organization_id, change_order.id) / f"{attachment_id}.pdf").unlink()
        except OSError:
            pass
    record_change_order_history(change_order, actor=actor, action="remove_pdf",
                                summary=f"Removed attached PDF '{gone.get('filename')}'",
                                changes=[{"field": "Attached PDF", "before": str(gone.get("filename")), "after": ""}])
    return True


# ---- Review hold (Joel, 18 Dec 2026): "on hold" stops the 2-day reminders to the reviewer and the red Needs
# Attention item for a change order that is emailed to Ben but deliberately not ready (zero migration). ----

def get_review_hold(change_order) -> Optional[dict[str, Any]]:
    if change_order is None or change_order.id is None:
        return None
    hold = _read_meta(change_order.organization_id, change_order.id).get("review_hold")
    return dict(hold) if isinstance(hold, dict) and hold.get("held") else None


def set_review_hold(change_order, held: bool, *, actor: str, note: str = "") -> bool:
    meta = _read_meta(change_order.organization_id, change_order.id)
    was = bool(isinstance(meta.get("review_hold"), dict) and meta["review_hold"].get("held"))
    held = bool(held)
    if was == held:
        return held
    now_text = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    who = (actor or "Unknown").strip() or "Unknown"
    meta["review_hold"] = {"held": True, "by": who, "at": now_text, "note": (note or "").strip()[:300]} if held else None
    meta["history"].append({
        "timestamp": now_text, "actor": who, "action": "review_hold" if held else "review_hold_released",
        "summary": ("Put on hold: no reminders to the reviewer until it is taken off hold"
                    if held else "Taken off hold: the reviewer is waited on and reminded again"),
        "changes": [{"field": "On hold", "before": "Yes" if was else "No", "after": "Yes" if held else "No"}],
    })
    _write_meta(change_order.organization_id, change_order.id, meta)
    return held


def get_include_receipts_and_invoices(change_order) -> bool:
    if change_order is None or change_order.id is None:
        return False
    meta = _read_meta(change_order.organization_id, change_order.id)
    return bool(meta.get("include_receipts_and_invoices", False))


def set_include_receipts_and_invoices(
    change_order,
    enabled: bool,
    *,
    actor: str,
) -> bool:
    enabled_bool = bool(enabled)
    meta = _read_meta(change_order.organization_id, change_order.id)
    previous = bool(meta.get("include_receipts_and_invoices", False))
    if previous == enabled_bool:
        return enabled_bool
    meta["include_receipts_and_invoices"] = enabled_bool
    meta["history"].append(
        {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            "actor": (actor or "Unknown").strip() or "Unknown",
            "action": "toggle_receipts",
            "summary": (
                "Enabled Include receipts and invoices"
                if enabled_bool
                else "Disabled Include receipts and invoices"
            ),
            "changes": [
                {
                    "field": "Include receipts and invoices",
                    "before": "On" if previous else "Off",
                    "after": "On" if enabled_bool else "Off",
                }
            ],
        }
    )
    _write_meta(change_order.organization_id, change_order.id, meta)
    return enabled_bool


def record_change_order_history(
    change_order,
    *,
    actor: str,
    action: str,
    summary: str,
    changes: Optional[list[dict[str, str]]] = None,
) -> dict[str, Any]:
    meta = _read_meta(change_order.organization_id, change_order.id)
    entry = {
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "actor": (actor or "Unknown").strip() or "Unknown",
        "action": (action or "edit").strip(),
        "summary": (summary or "Updated change order").strip(),
        "changes": [
            {
                "field": str(c.get("field") or ""),
                "before": str(c.get("before") if c.get("before") is not None else ""),
                "after": str(c.get("after") if c.get("after") is not None else ""),
            }
            for c in (changes or [])
        ],
    }
    meta["history"].append(entry)
    _write_meta(change_order.organization_id, change_order.id, meta)
    return entry


def list_change_order_history(change_order) -> list[dict[str, Any]]:
    if change_order is None or change_order.id is None:
        return []
    meta = _read_meta(change_order.organization_id, change_order.id)
    entries = list(meta.get("history") or [])
    entries.reverse()
    return entries


def list_project_supporting_invoices_and_receipts(change_order) -> list[SupportingAttachment]:
    """Return active supplier invoice documents and field receipt photos for this CO's project."""
    if change_order is None or not change_order.project_id:
        return []

    org_id = change_order.organization_id
    project_id = change_order.project_id
    attachments: list[SupportingAttachment] = []
    seen_sha: set[str] = set()

    # 1. Uploaded / linked Document records of type INVOICE or PURCHASE attached to this project.
    try:
        from sqlalchemy import and_, exists
        from sqlalchemy.orm import aliased
        from app.models.documents import (
            CONTEXT_PERSON,
            CONTEXT_PROJECT,
            SENSITIVITY_FINANCIAL,
            SENSITIVITY_STANDARD,
            STATUS_ACTIVE,
            Document,
            DocumentLink,
        )
        from app.services.documents.sources import read_version_bytes

        person_link = aliased(DocumentLink)
        docs = (
            Document.query.join(DocumentLink, DocumentLink.document_id == Document.id)
            .filter(
                Document.organization_id == org_id,
                Document.status == STATUS_ACTIVE,
                Document.document_type.in_(("INVOICE", "PURCHASE")),
                Document.sensitivity.in_((SENSITIVITY_STANDARD, SENSITIVITY_FINANCIAL)),
                DocumentLink.context_kind == CONTEXT_PROJECT,
                DocumentLink.project_id == project_id,
                DocumentLink.unlinked_at.is_(None),
                ~exists().where(
                    and_(
                        person_link.document_id == Document.id,
                        person_link.unlinked_at.is_(None),
                        person_link.context_kind == CONTEXT_PERSON,
                    )
                ),
            )
            .order_by(Document.created_at.asc(), Document.id.asc())
            .all()
        )
        for doc in docs:
            version = doc.current_version
            if version is None:
                continue
            media = (version.media_type or "").lower()
            if media not in {"application/pdf", "image/jpeg", "image/png", "image/gif"}:
                continue
            if version.sha256 and version.sha256 in seen_sha:
                continue
            try:
                raw = read_version_bytes(version)
            except Exception:
                current_app.logger.warning(
                    "Skipping unreadable project invoice document %s for CO %s",
                    doc.id,
                    change_order.id,
                    exc_info=True,
                )
                continue
            if version.sha256:
                seen_sha.add(version.sha256)
            label_parts = [p for p in [doc.counterparty, doc.title or version.original_filename] if p]
            attachments.append(
                SupportingAttachment(
                    source_kind="document",
                    label=" — ".join(label_parts) or version.original_filename,
                    filename=version.original_filename or "invoice.pdf",
                    media_type=media,
                    sha256=version.sha256 or "",
                    data=raw,
                )
            )
    except Exception:
        current_app.logger.warning("Failed listing project invoice documents for CO %s", change_order.id, exc_info=True)

    # 2. FieldReceipt photos attached to this project.
    try:
        from app.models.field_operations import FieldReceipt
        from app.services.build import open_field_display_file, open_original_file

        receipts = (
            FieldReceipt.query.filter_by(organization_id=org_id, project_id=project_id)
            .order_by(FieldReceipt.receipt_date.asc(), FieldReceipt.id.asc())
            .all()
        )
        for rec in receipts:
            orig = rec.image
            if orig is None or not orig.stored_relative_path:
                continue
            if orig.sha256_hex and orig.sha256_hex in seen_sha:
                continue
            try:
                display = open_field_display_file(orig)
                if display is not None:
                    path, media = display
                else:
                    path = open_original_file(orig)
                    media = (orig.mime_type or "").lower()
                if path is None:
                    continue
                media = (media or "").lower()
                if media not in {"application/pdf", "image/jpeg", "image/png", "image/gif"}:
                    continue
                raw = Path(path).read_bytes()
            except Exception:
                current_app.logger.warning(
                    "Skipping unreadable field receipt %s for CO %s",
                    rec.id,
                    change_order.id,
                    exc_info=True,
                )
                continue
            if orig.sha256_hex:
                seen_sha.add(orig.sha256_hex)
            supplier = rec.shown_supplier or "Supplier Receipt"
            date_str = rec.receipt_date.isoformat() if rec.receipt_date else ""
            amt_str = f"${rec.shown_amount:,.2f}" if rec.shown_amount is not None else ""
            parts = [p for p in [rec.number, supplier, date_str, amt_str] if p]
            attachments.append(
                SupportingAttachment(
                    source_kind="field_receipt",
                    label=" · ".join(parts),
                    filename=orig.original_filename or f"{rec.number}.jpg",
                    media_type=media,
                    sha256=orig.sha256_hex or "",
                    data=raw,
                )
            )
    except Exception:
        current_app.logger.warning("Failed listing field receipts for CO %s", change_order.id, exc_info=True)

    return attachments


def count_project_supporting_invoices_and_receipts(change_order) -> int:
    return len(list_project_supporting_invoices_and_receipts(change_order))


def _image_attachment_to_pdf_bytes(att: SupportingAttachment, change_order_number: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.units import inch
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas

    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=letter)
    page_w, page_h = letter
    margin = 0.6 * inch

    # Header bar matching the CO PDF style
    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(colors.HexColor("#1f3a5f"))
    c.drawString(margin, page_h - 0.5 * inch, f"Supporting Receipt / Supplier Invoice — {change_order_number}")
    c.setFont("Helvetica", 9)
    c.setFillColor(colors.HexColor("#555555"))
    c.drawString(margin, page_h - 0.68 * inch, (att.label or att.filename)[:110])
    c.setStrokeColor(colors.HexColor("#c79a2b"))
    c.setLineWidth(1.2)
    c.line(margin, page_h - 0.78 * inch, page_w - margin, page_h - 0.78 * inch)

    img = ImageReader(io.BytesIO(att.data))
    iw, ih = img.getSize()
    max_w = page_w - 2 * margin
    max_h = page_h - 1.5 * inch
    scale = min(max_w / max(iw, 1), max_h / max(ih, 1))
    draw_w = iw * scale
    draw_h = ih * scale
    x = (page_w - draw_w) / 2
    y = margin + (max_h - draw_h) / 2
    c.drawImage(img, x, y, width=draw_w, height=draw_h, preserveAspectRatio=True, mask="auto")
    c.showPage()
    c.save()
    return buf.getvalue()


def append_supporting_invoices_to_pdf(base_pdf_bytes: bytes, change_order) -> bytes:
    """When include_receipts_and_invoices is ON, append project supplier invoices/receipts to the CO PDF."""
    extras = list_extra_pdfs(change_order)
    include_receipts = get_include_receipts_and_invoices(change_order)
    attachments = list_project_supporting_invoices_and_receipts(change_order) if include_receipts else []
    if not extras and not attachments:
        return base_pdf_bytes

    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    base_reader = PdfReader(io.BytesIO(base_pdf_bytes))
    for page in base_reader.pages:
        writer.add_page(page)

    co_num = getattr(change_order, "number", "") or "Change Order"
    for extra in extras:  # the PDFs Joel chose for this change order come first, then receipts and invoices
        raw = extra_pdf_bytes(change_order, extra.get("id"))
        if raw is None:
            raise ValueError(f"Attached PDF '{extra.get('filename')}' could not be found. Please attach it again before sending.")
        extra_reader = PdfReader(io.BytesIO(raw))
        if extra_reader.is_encrypted:
            extra_reader.decrypt("")
        for page in extra_reader.pages:
            writer.add_page(page)
    for att in attachments:
        try:
            if att.media_type == "application/pdf":
                att_reader = PdfReader(io.BytesIO(att.data))
                if att_reader.is_encrypted:
                    try:
                        decrypted = att_reader.decrypt("")
                    except Exception:
                        decrypted = 0
                    if not decrypted:
                        raise ValueError(
                            f"Supplier invoice '{att.filename}' is password-protected and cannot be attached to {co_num}."
                        )
                for page in att_reader.pages:
                    writer.add_page(page)
            elif att.media_type in {"image/jpeg", "image/png", "image/gif"}:
                img_pdf = _image_attachment_to_pdf_bytes(att, co_num)
                att_reader = PdfReader(io.BytesIO(img_pdf))
                for page in att_reader.pages:
                    writer.add_page(page)
        except ValueError:
            raise
        except Exception as exc:
            current_app.logger.error(
                "Could not append supporting attachment %s to CO %s PDF",
                att.filename,
                getattr(change_order, "id", None),
                exc_info=True,
            )
            raise ValueError(
                f"Supplier invoice '{att.filename}' could not be merged into {co_num}. "
                "Please check or replace the file before sending."
            ) from exc

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
