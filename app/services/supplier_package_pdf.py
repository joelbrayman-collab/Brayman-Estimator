"""Supplier Package PDF (FG-029). Same frozen facts as HTML. No order side effect."""

from __future__ import annotations

from html import escape
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.services.supplier_catalogue import contractor_identity, package_readiness_label
from app.services.local_time import format_local


def generate_supplier_package_pdf(package) -> BytesIO:
    contractor = contractor_identity(package.organization_id)
    supplier = package.supplier
    location = package.supplier_location
    project = package.project
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title=f"Supplier Package {package.id}",
    )
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "SupplierPkgTitle",
        parent=styles["Heading1"],
        fontSize=14,
        textColor=colors.HexColor("#1f3a5f"),
        spaceAfter=6,
    )
    heading = ParagraphStyle(
        "SupplierPkgHeading",
        parent=styles["Heading2"],
        fontSize=11,
        textColor=colors.HexColor("#1f3a5f"),
        spaceBefore=10,
        spaceAfter=4,
    )
    body = ParagraphStyle("SupplierPkgBody", parent=styles["Normal"], fontSize=8, leading=11)
    small = ParagraphStyle(
        "SupplierPkgSmall",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#333333"),
    )
    story = []
    story.append(Paragraph(escape(contractor["product_name"]) + " — Supplier Package", title))
    if package.demo_synthetic:
        story.append(Paragraph("<b>DEMO / SYNTHETIC</b> — sample prices and availability.", small))
    story.append(
        Paragraph(
            "Check current prices and availability with the supplier. "
            "Not a submitted purchase order. Not a customer estimate.",
            small,
        )
    )
    story.append(Spacer(1, 8))
    meta = [
        ["Contractor", contractor["customer_facing_name"]],
        ["Project", project.name if project is not None else str(package.project_id)],
        ["Supplier", supplier.legal_name if supplier is not None else str(package.supplier_id)],
        ["Branch", location.display_name if location is not None else str(package.supplier_location_id)],
        ["Package status", package.status],
        ["Readiness", package_readiness_label(package)],
        [
            "Issued",
            format_local(package.issued_at),
        ],
        ["Issued by", package.issued_by_display_name or "—"],
    ]
    table = Table([[key, Paragraph(escape(str(value)), body)] for key, value in meta],
                  colWidths=[1.6 * inch, doc.width - 12 - 1.6 * inch])
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    story.append(table)
    story.append(Paragraph("Package lines", heading))
    header = [
        "Requirement",
        "SKU",
        "Quantity",
        "Pick qty",
        "Recorded price",
        "Availability",
        "Product match",
        "Delivery",
    ]
    data = [header]
    unresolved = []
    matches = {"MAPPED": "Matched", "REVIEW_REQUIRED": "Review needed", "UNRESOLVED": "No match"}
    for line in package.lines:
        if line.mapping_status != "MAPPED":
            unresolved.append(line)
        price = "—"
        if line.price_amount is not None:
            captured = (
                line.price_captured_at.strftime("%Y-%m-%d")
                if line.price_captured_at
                else ""
            )
            price = f"{line.price_currency} {line.price_amount} {line.requirement_uom} {captured}".strip()
        from app.presentation.availability import availability_label

        avail = availability_label(line.availability_status)
        pick = "—"
        if line.sales_qty is not None:
            pick = f"{line.sales_qty} {line.sales_uom or ''}".strip()
        sku = line.supplier_sku or "—"
        if line.demo_synthetic:
            sku = f"{sku} (DEMO)"
        data.append(
            [
                Paragraph(
                    escape(f"{line.canonical_material_code} {line.canonical_material_name}"),
                    body,
                ),
                Paragraph(escape(sku), body),
                Paragraph(escape(f"{line.requirement_qty} {line.requirement_uom}"), body),
                Paragraph(escape(pick), body),
                Paragraph(escape(price), body),
                Paragraph(escape(str(avail)), body),
                Paragraph(escape(matches.get(line.mapping_status, "Review needed")), body),
                Paragraph(escape(line.delivery_stage or "—"), body),
            ]
        )
    lines_table = Table(
        data,
        repeatRows=1,
        colWidths=[(doc.width - 12) * pct / 100 for pct in (18, 11, 10, 10, 13, 15, 13, 10)],
    )
    lines_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a5f")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cccccc")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(lines_table)
    story.append(Paragraph("Unresolved items", heading))
    if unresolved:
        for line in unresolved:
            story.append(
                Paragraph(
                    escape(
                        f"{line.canonical_material_code} — {line.requirement_qty} "
                        f"{line.requirement_uom} — {matches.get(line.mapping_status, 'Review needed')}"
                    ),
                    body,
                )
            )
    else:
        story.append(Paragraph("None.", body))
    story.append(Paragraph("Pick / load grouping", heading))
    story.append(
        Paragraph(
            "Check delivery stage, product code, quantity, unit and branch before loading. "
            "This package does not book a delivery.",
            small,
        )
    )

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor("#1f3a5f"))
        left = document.leftMargin + 6
        right = document.pagesize[0] - document.rightMargin - 6
        for x, value in [(left, contractor["customer_facing_name"]),
                         (left + 0.45 * document.width, project.name if project else "")]:
            text = " ".join((value or "").split())
            if canvas.stringWidth(text, "Helvetica", 9) > document.width * 0.40:
                while text and canvas.stringWidth(text + "…", "Helvetica", 9) > document.width * 0.40:
                    text = text[:-1]
                text += "…"
            canvas.drawString(x, 24, text)
        canvas.drawRightString(right, 24, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    buffer.seek(0)
    return buffer
