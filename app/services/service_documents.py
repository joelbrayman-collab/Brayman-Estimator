"""PDFs for the service side: the quick quote the customer reviews and the service invoice. Drawn only from the frozen
snapshot (quote) or the invoice record, with the company's own name: no other company's name appears."""
from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#1f3a5f")


def _m(value) -> str:
    return f"${Decimal(str(value)):,.2f}"


def _tax_label(percent):
    return f"HST {Decimal(str(percent)).normalize():f}%"


def _styles():
    base = getSampleStyleSheet()
    return {
        "brand": ParagraphStyle("b", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=15, leading=18, textColor=INK),
        "title": ParagraphStyle("t", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=13, leading=16),
        "body": ParagraphStyle("p", parent=base["Normal"], fontSize=9.5, leading=12.5),
        "small": ParagraphStyle("s", parent=base["Normal"], fontSize=8, leading=10, textColor=colors.HexColor("#3a414b")),
    }


def _p(text, style):
    return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), style)


def _table(rows, widths):
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), INK), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#c9ced6"))]))
    if len(widths) == 1:
        t.setStyle(TableStyle([("ALIGN", (0, 0), (0, -1), "LEFT")]))
    return t


def _totals(rows):
    t = Table(rows, colWidths=[4.9 * inch, 1.6 * inch])
    t.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                           ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                           ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#edf2f7")),
                           ("TEXTCOLOR", (0, -1), (-1, -1), INK)]))
    return t


def _build(story, title) -> bytes:
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.8 * inch, rightMargin=0.8 * inch, topMargin=0.7 * inch,
                      bottomMargin=0.7 * inch, title=title, author="").build(story)
    return buf.getvalue()


def quote_snapshot(quote, totals) -> dict:
    """Everything the customer sees, as plain data, so it can be frozen and hashed."""
    from app.models.organization import Organization
    from app import db

    org = db.session.get(Organization, quote.organization_id)
    return {
        "company": (getattr(org, "display_name", None) or getattr(org, "legal_name", None) or "").strip(),
        "number": quote.number, "summary": quote.summary, "details": quote.details or "",
        "customer": quote.client.name, "site": quote.location.label,
        "site_address": getattr(quote.location, "street_address", None) or "",
        "contact": quote.contact.name if quote.contact else "",
        "lines": [{"description": l.description, "quantity": str(l.quantity), "unit_price": str(l.unit_price),
                   "amount": str((Decimal(l.quantity) * Decimal(l.unit_price)).quantize(Decimal("0.01")))} for l in quote.lines],
        "subtotal": str(totals["subtotal"]), "tax_percent": str(quote.tax_percent), "tax": str(totals["tax"]),
        "total": str(totals["total"]),
    }


def render_quote_pdf(snap: dict, *, approval_note: str = "", sha256: str = "") -> bytes:
    st = _styles()
    story = [_p(snap["company"], st["brand"]), Spacer(1, 6), _p(f"QUOTATION {snap['number']}", st["title"]), Spacer(1, 8),
             _p(f"Prepared for {snap['customer']}" + (f", attention {snap['contact']}" if snap["contact"] else ""), st["body"]),
             _p(f"Work at {snap['site']}" + (f", {snap['site_address']}" if snap["site_address"] else ""), st["body"]),
             Spacer(1, 6), _p(snap["summary"], st["title"])]
    if snap["details"]:
        story += [Spacer(1, 4), _p(snap["details"], st["body"])]
    rows = [["Description", "Qty", "Price each", "Amount"]] + [
        [Paragraph(escape(l["description"]), st["body"]), l["quantity"], _m(l["unit_price"]), _m(l["amount"])] for l in snap["lines"]]
    story += [Spacer(1, 10), _table(rows, [3.7 * inch, 0.7 * inch, 1.0 * inch, 1.1 * inch]), Spacer(1, 8),
              _totals([["Before tax", _m(snap["subtotal"])], [_tax_label(snap["tax_percent"]), _m(snap["tax"])],
                       ["Total", _m(snap["total"])]]), Spacer(1, 12),
              _p("This is a quotation for the work described. Anything not listed is not included. Extra work is quoted "
                 "and approved before it is done.", st["small"])]
    if approval_note:
        story += [Spacer(1, 8), _p(approval_note, st["body"])]
    if sha256:
        story += [Spacer(1, 6), _p(f"Quotation record {sha256[:16]}", st["small"])]
    return _build(story, f"Quotation {snap['number']}")


def render_invoice_pdf(invoice, order, *, company: str, bill_to: str, site: str, paid_lines=()) -> bytes:
    st = _styles()
    story = [_p(company, st["brand"]), Spacer(1, 6), _p(f"INVOICE {invoice.number}", st["title"]), Spacer(1, 8),
             _p(f"Billed to {bill_to}", st["body"]), _p(f"Work at {site} ({order.number}: {order.summary})", st["body"]),
             _p(f"Invoice date {invoice.created_at:%Y-%m-%d}", st["body"]), Spacer(1, 10)]
    rows = [["Work and materials"]] + [[Paragraph(escape(line), st["body"])] for line in invoice.description.split("\n") if line.strip()]
    story += [_table(rows, [6.5 * inch]), Spacer(1, 8),
              _totals([["Before tax", _m(invoice.subtotal)], [_tax_label(invoice.tax_percent), _m(invoice.tax_amount)],
                       ["Total", _m(invoice.total)], ["Paid", _m(invoice.amount_paid)],
                       ["Balance due", _m(Decimal(invoice.total) - Decimal(invoice.amount_paid))]])]
    for line in paid_lines:
        story += [Spacer(1, 3), _p(line, st["small"])]
    if invoice.status == "VOID":
        story += [Spacer(1, 8), _p("VOID: " + (invoice.void_reason or ""), st["body"])]
    return _build(story, f"Invoice {invoice.number}")


def render_handover_pdf(h: dict) -> bytes:
    from app.services.warranty import STATUS_WORDS

    st = _styles()
    story = [_p(h["company"], st["brand"]), Spacer(1, 6), _p("JOB HANDOVER AND WARRANTY SUMMARY", st["title"]), Spacer(1, 8),
             _p(f"Job: {h['project'].name}", st["body"]),
             _p(f"Customer: {h['customer']}" + (f", {h['site']}" if h["site"] else ""), st["body"]),
             _p("Status: " + ("Closed out." if h["closed"] else "Not yet closed out."), st["body"])]
    if h["open_punch"]:
        story.append(_p(f"Open punch list items: {h['open_punch']}.", st["body"]))
    story.append(Spacer(1, 10))
    if h["warranties"]:
        rows = [["Covered", "Starts", "Ends", "Status"]] + [
            [Paragraph(escape(w.description + (f" ({w.provider})" if w.provider else "")), st["body"]), str(w.starts_on),
             str(w.expires_on), STATUS_WORDS[s]]
            for w, s in h["warranties"]]
        story.append(_table(rows, [3.4 * inch, 1.0 * inch, 1.0 * inch, 1.1 * inch]))
        for w, _ in h["warranties"]:
            if w.terms:
                story += [Spacer(1, 6), _p(f"{w.description}: {w.terms}", st["small"])]
    else:
        story.append(_p("No warranties are recorded for this job.", st["body"]))
    story += [Spacer(1, 12), _p("To report a problem, contact us and say which item is affected and when you noticed it.", st["small"])]
    return _build(story, "Job handover")
