"""Letter sheets for screens a contractor would carry on paper.

The caller passes the facts already on the screen. This module does not
read the database and does not keep a second copy of those facts.
"""

from __future__ import annotations

from io import BytesIO

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

NAVY = HexColor("#1E395B")
GOLD = HexColor("#C99D2E")


def render_fact_sheet(title: str, sections: list[tuple[str, list[str]]]) -> bytes:
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=1.05 * inch,
        bottomMargin=0.75 * inch,
        title=title,
    )
    styles = getSampleStyleSheet()
    heading = ParagraphStyle(
        "DeskPrintHeading",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        textColor=NAVY,
        fontSize=20,
        leading=25,
        spaceAfter=8,
    )
    section = ParagraphStyle(
        "DeskPrintSection",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        textColor=NAVY,
        fontSize=14,
        leading=18,
        spaceBefore=10,
        spaceAfter=4,
    )
    body = ParagraphStyle(
        "DeskPrintBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=12,
        leading=17,
        spaceAfter=6,
    )

    def _page(canvas, document):
        canvas.saveState()
        left = document.leftMargin + 6
        right = letter[0] - document.rightMargin - 6
        canvas.setFillColor(NAVY)
        canvas.setFont("Helvetica-Bold", 13)
        canvas.drawString(left, letter[1] - 52, "CalibraytAI")
        canvas.setStrokeColor(GOLD)
        canvas.setLineWidth(2)
        canvas.line(left, letter[1] - 63, right, letter[1] - 63)
        canvas.setFont("Helvetica", 10)
        canvas.drawRightString(right, 0.45 * inch, f"Page {document.page}")
        canvas.restoreState()

    story = [Paragraph(_escape(title), heading), Spacer(1, 6)]
    for name, lines in sections:
        story.append(Paragraph(_escape(name), section))
        if not lines:
            story.append(Paragraph("—", body))
            continue
        for line in lines:
            story.append(Paragraph(_escape(line), body))
    doc.build(story, onFirstPage=_page, onLaterPages=_page)
    return buffer.getvalue()


def _escape(value: str) -> str:
    return (
        (value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
