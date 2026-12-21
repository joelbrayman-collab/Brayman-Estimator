"""Assemble a SIGN-C executed PDF from an immutable pre-sign PDF plus an audit page.

Does not re-render the commercial document. The executed SHA is not printed on
the audit page (circular). Raw tokens and internal database ids are omitted.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Optional

from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models.signing import DOCUMENT_FAMILY_CHANGE_ORDER, DOCUMENT_FAMILY_INTERNAL_APPROVAL, ROLE_CUSTOMER, link_signer
from app.models.user import User


def _escape(text) -> str:
    if not text:
        return ""
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\n", "<br/>")
    )


def _format_day(value: Optional[datetime]) -> str:
    if value is None:
        return "—"
    return value.strftime("%B %d, %Y").replace(" 0", " ")


def _countersigner_name(request) -> str:
    user_id = getattr(request, "countersigned_by_user_id", None)
    if user_id:
        from app import db

        user = db.session.get(User, user_id)
        name = (user.display_name if user is not None else "") or ""
        if name.strip():
            return name.strip()
    return (getattr(request, "countersigned_by_identifier", None) or "").strip()


def _audit_page_pdf(*, rows: list[tuple[str, str]], is_synthetic: bool) -> bytes:
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
        topMargin=0.7 * inch,
        bottomMargin=0.7 * inch,
        title="Signing completion record",
    )
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "SignCTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=14,
        leading=18,
        spaceAfter=8,
    )
    body = ParagraphStyle(
        "SignCBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
    )
    label = ParagraphStyle(
        "SignCLabel",
        parent=body,
        fontName="Helvetica-Bold",
    )
    flowables = [
        Paragraph("Who signed this document", title),
        Paragraph(
            "The pages above are the original document. "
            "This last page records the names of the people who signed.",
            body,
        ),
        Spacer(1, 10),
    ]
    if is_synthetic:
        flowables.append(
            Paragraph(
                "SYNTHETIC / TECHNICAL UAT ONLY. NOT FOR EXECUTION. NOT A CUSTOMER SEND.",
                body,
            )
        )
        flowables.append(Spacer(1, 10))
    table_data = [
        [Paragraph(_escape(name), label), Paragraph(_escape(value) or "—", body)]
        for name, value in rows
    ]
    table = Table(table_data, colWidths=[2.3 * inch, 4.6 * inch])
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    flowables.append(table)
    document.build(flowables)
    return buffer.getvalue()


def assemble_executed_pdf(
    frozen_pdf_bytes: bytes,
    request,
    *,
    document_reference: str,
    executed_at: datetime,
) -> bytes:
    """Return new executed PDF bytes. Caller retains them separately from the freeze."""
    if not frozen_pdf_bytes:
        raise ValueError("Frozen pre-sign PDF is empty.")
    customer = link_signer(request)
    _ = ROLE_CUSTOMER
    consent = request.consent_version
    family = request.document_family or ""
    source_label = "Change Order" if family == DOCUMENT_FAMILY_CHANGE_ORDER else "Contract"
    who = "Customer"
    if family == "QUOTATION":  # 16 Nov 2026
        source_label = "Quotation"
    if family == DOCUMENT_FAMILY_INTERNAL_APPROVAL:  # 3 Nov 2026: the approver of an internal document
        source_label, who = "Internal approval", "Approver"
    customer_name = (customer.confirmed_signer_name if customer else "") or ""
    countersigner = _countersigner_name(request)
    rows = [
        ("Signed by", customer_name),
        ("Signed on", _format_day(customer.signed_at if customer else None)),
        (f"{who} email", (customer.invited_email if customer else "") or ""),
        (
            "Countersigned by",
            countersigner if request.countersign_required else "Not required",
        ),
        (
            "Countersigned on",
            _format_day(request.countersigned_at)
            if request.countersign_required
            else "—",
        ),
        ("Organization email", request.countersigned_by_identifier or ""),
        ("Completed on", _format_day(executed_at)),
        ("Document", source_label),
        ("Document family", family),
        ("Document reference", document_reference or request.request_number or ""),
        ("Signing request", request.request_number or ""),
        ("Pre-sign SHA-256", request.frozen_artifact.sha256 if request.frozen_artifact else ""),
        ("Consent version", consent.version_code if consent else ""),
        (f"{who} IP", (customer.completion_ip if customer else "") or ""),
        (
            f"{who} user-agent",
            (customer.user_agent if customer else "") or "",
        ),
    ]
    audit_bytes = _audit_page_pdf(
        rows=rows,
        is_synthetic=(request.authority_class or "") == "SYNTHETIC_UAT",
    )
    writer = PdfWriter()
    for page in PdfReader(BytesIO(frozen_pdf_bytes)).pages:
        writer.add_page(page)
    for page in PdfReader(BytesIO(audit_bytes)).pages:
        writer.add_page(page)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def assemble_signed_record_pdf(frozen_pdf_bytes: bytes, *, rows: list[tuple[str, str]], is_synthetic: bool) -> bytes:
    """Supplier documents (Joel, 20 Oct 2026): the frozen document plus one signing-record page, rows given by the caller."""
    if not frozen_pdf_bytes:
        raise ValueError("Frozen pre-sign PDF is empty.")
    audit_bytes = _audit_page_pdf(rows=rows, is_synthetic=is_synthetic)
    writer = PdfWriter()
    for page in PdfReader(BytesIO(frozen_pdf_bytes)).pages:
        writer.add_page(page)
    for page in PdfReader(BytesIO(audit_bytes)).pages:
        writer.add_page(page)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _overlay_page(width: float, height: float, draw_fn) -> object:
    from reportlab.pdfgen import canvas as rl_canvas

    buf = BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(width, height))
    draw_fn(c, width, height)
    c.save()
    return PdfReader(BytesIO(buf.getvalue())).pages[0]


def stamp_executed_pdf_copy(executed_pdf_bytes: bytes, request) -> bytes:
    """Overlay visible electronic-execution stamps onto a customer/office executed PDF copy without
    mutating the immutable retained artifact on disk. Idempotent if already stamped."""
    if not executed_pdf_bytes or request is None:
        return executed_pdf_bytes
    try:
        reader = PdfReader(BytesIO(executed_pdf_bytes))
        if not reader.pages:
            return executed_pdf_bytes
        first_text = reader.pages[0].extract_text() or ""
        if "ELECTRONICALLY EXECUTED" in first_text:
            return executed_pdf_bytes

        customer = link_signer(request)
        customer_name = ((customer.confirmed_signer_name if customer else "") or "").strip() or "Customer"
        customer_date = _format_day(customer.signed_at if customer else None)
        countersigner = _countersigner_name(request)
        countersigned_date = _format_day(getattr(request, "countersigned_at", None))
        req_num = (getattr(request, "request_number", None) or "").strip()

        from reportlab.lib.colors import HexColor

        green_dark = HexColor("#166534")
        green_bg = HexColor("#eef6f0")
        ink = HexColor("#1c1f24")
        muted = HexColor("#4b5563")

        def _draw_top_badge(c, w, h):
            box_w = 225.0
            box_h = 54.0 if countersigner else 42.0
            x = w - box_w - 28.0
            y = h - box_h - 20.0
            c.saveState()
            c.setFillColor(green_bg)
            c.setStrokeColor(green_dark)
            c.setLineWidth(1.2)
            c.roundRect(x, y, box_w, box_h, 5, stroke=1, fill=1)
            c.setFillColor(green_dark)
            c.setFont("Helvetica-Bold", 8.5)
            c.drawString(x + 8, y + box_h - 13, "ELECTRONICALLY EXECUTED  \u00b7  CaliSIGN")
            c.setFillColor(ink)
            c.setFont("Helvetica", 7.5)
            c.drawString(x + 8, y + box_h - 24, f"Signed: {customer_name[:28]} ({customer_date})")
            if countersigner:
                c.drawString(x + 8, y + box_h - 34, f"Countersigned: {countersigner[:24]} ({countersigned_date})")
                c.setFillColor(muted)
                c.setFont("Helvetica", 6.8)
                c.drawString(x + 8, y + 6, f"Ref: {req_num}  \u00b7  Audit certificate on final page")
            else:
                c.setFillColor(muted)
                c.setFont("Helvetica", 6.8)
                c.drawString(x + 8, y + 6, f"Ref: {req_num}  \u00b7  Audit certificate on final page")
            c.restoreState()

        def _draw_sig_block(c, w, h):
            margin = 42.0
            box_w = w - 2 * margin
            box_h = 84.0
            x = margin
            y = 46.0
            c.saveState()
            c.setFillColor(HexColor("#ffffff"))
            c.setStrokeColor(green_dark)
            c.setLineWidth(1.2)
            c.roundRect(x, y, box_w, box_h, 6, stroke=1, fill=1)
            c.setFillColor(green_bg)
            c.rect(x + 1, y + box_h - 20, box_w - 2, 19, stroke=0, fill=1)
            c.setFillColor(green_dark)
            c.setFont("Helvetica-Bold", 9)
            c.drawString(x + 10, y + box_h - 14, "ELECTRONICALLY SIGNED & EXECUTED  \u00b7  CaliSIGN")
            c.setFillColor(ink)
            c.setFont("Helvetica-Bold", 8.5)
            c.drawString(x + 10, y + 46, "Owner / Client Signature:")
            c.setFont("Helvetica-Oblique", 9.5)
            c.drawString(x + 132, y + 46, f"/s/ {customer_name[:38]}")
            c.setFont("Helvetica", 8.5)
            c.drawRightString(x + box_w - 10, y + 46, f"Date: {customer_date}")
            if countersigner:
                c.setFont("Helvetica-Bold", 8.5)
                c.drawString(x + 10, y + 26, "Contractor Signature:")
                c.setFont("Helvetica-Oblique", 9.5)
                c.drawString(x + 132, y + 26, f"/s/ {countersigner[:38]}")
                c.setFont("Helvetica", 8.5)
                c.drawRightString(x + box_w - 10, y + 26, f"Date: {countersigned_date}")
            c.setFillColor(muted)
            c.setFont("Helvetica", 7.2)
            c.drawString(
                x + 10,
                y + 8,
                f"Reference: {req_num}  \u00b7  Verified electronic signature record attached on the final page.",
            )
            c.restoreState()

        # Last pre-audit page (the final page is the CaliSIGN audit certificate when len(pages) >= 2).
        sig_page_index = len(reader.pages) - 2 if len(reader.pages) >= 2 else 0
        writer = PdfWriter()
        for idx, page in enumerate(reader.pages):
            w = float(page.mediabox.width)
            h = float(page.mediabox.height)
            if idx == 0:
                page.merge_page(_overlay_page(w, h, _draw_top_badge))
            if idx == sig_page_index:
                page.merge_page(_overlay_page(w, h, _draw_sig_block))
            writer.add_page(page)
        out = BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception:  # noqa: BLE001 - never break delivery if an unusual PDF fails overlay
        return executed_pdf_bytes
