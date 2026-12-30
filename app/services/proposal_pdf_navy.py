"""The Brayman proposal PDF in Joel's approved navy design (23 Dec 2026).

Navy header with the logo straight on it, gold rules, cream table headers, Times titles, numbered section pages, a
commercial terms page and a final sign-off page that tells the client how they accept and sign. Every proposal is
drawn from its own snapshot (``proposal`` and its sections), so the page set follows the data and nothing is typed in
by hand. ``proposal_pdf.generate_proposal_pdf`` calls this; it is the one proposal PDF the office copy, the Ben approval
(CaliSIGN) and the client's copy all use.
"""

from __future__ import annotations

import re
from decimal import Decimal
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

NAVY = colors.Color(0.137255, 0.211765, 0.278431)
GRAY = colors.Color(0.34902, 0.380392, 0.415686)
CREAM = colors.Color(0.952941, 0.941176, 0.917647)
ZEBRA = colors.Color(0.976471, 0.972549, 0.964706)
GOLD = colors.Color(0.705882, 0.588235, 0.376471)
LINE = colors.Color(0.82, 0.82, 0.80)

OFFICE_ADDRESS = "411 St. John Street, Merrickville, Ontario K0G 1N0"
OFFICE_COPY_LINE = "OFFICE COPY \u2014 NOT ISSUED. Proposals go to clients only through CalibraytAI."
LOGO_STATIC = "branding/brayman-construction-logo-dark.png"  # white text, transparent: sits straight on the navy

FRAME_X, FRAME_W = 48, 516  # tables run the full 516; text is indented 6 so it starts at x = 54
FRAME_BOTTOM, FRAME_TOP = 54, 675
TEXT_INDENT = 6
GROUP_CAPACITY = 560  # points of scope that comfortably fill one page (estimate used only to group sections)


def _style(name, **kw):
    base = dict(fontName="Helvetica", fontSize=10, leading=15, textColor=NAVY, leftIndent=TEXT_INDENT,
                rightIndent=TEXT_INDENT, spaceAfter=8)
    base.update(kw)
    return ParagraphStyle(name, **base)


STYLES = {
    "eyebrow": _style("eyebrow", fontName="Helvetica-Bold", fontSize=9, leading=13, textColor=GRAY, spaceAfter=5),
    "title": _style("title", fontName="Times-Roman", fontSize=29, leading=34, spaceAfter=18),
    "heading": _style("heading", fontName="Helvetica-Bold", fontSize=12, leading=16, spaceBefore=14, spaceAfter=8),
    "heading_tight": _style("heading_tight", fontName="Helvetica-Bold", fontSize=12, leading=16, spaceBefore=14,
                            spaceAfter=3),
    "body": _style("body"),
    "lead": _style("lead", fontSize=10, leading=15, spaceAfter=8),
    "note": _style("note", fontSize=9, leading=12, textColor=GRAY, spaceAfter=6),
    "meta": _style("meta", fontSize=9, leading=12, textColor=GRAY, spaceAfter=20),
    "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=9.3, leading=12.5, textColor=NAVY),
    "cell_right": ParagraphStyle("cell_right", fontName="Helvetica", fontSize=9.3, leading=12.5, textColor=NAVY,
                                 alignment=2),
    "head": ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=9, leading=13, textColor=GRAY),
    "head_right": ParagraphStyle("head_right", fontName="Helvetica-Bold", fontSize=9, leading=13, textColor=GRAY,
                                 alignment=2),
    "row10": ParagraphStyle("row10", fontName="Helvetica", fontSize=10, leading=15, textColor=NAVY),
    "row12": ParagraphStyle("row12", fontName="Helvetica-Bold", fontSize=12, leading=16, textColor=NAVY),
}


# ------------------------------------------------------------------------------------------------------ helpers
def _escape(text) -> str:
    from app.services.proposal_pdf import _escape as esc

    return esc(text)


def _money(value) -> str:
    from app.services.proposal_pdf import _money as m

    return m(value)


def _paragraphs(text, style="body"):
    """A free-text field as paragraphs: blank lines split paragraphs, single line breaks are kept."""
    out = []
    for block in re.split(r"\n\s*\n", str(text or "").strip()):
        block = block.strip()
        if block:
            out.append(Paragraph(_escape(block).replace("\n", "<br/>"), STYLES[style]))
    return out


def _tax_name(proposal) -> str:
    try:
        return "HST" if abs(float(proposal.tax_percent or 0) - 13.0) < 0.01 else "Tax"
    except (TypeError, ValueError):
        return "Tax"


def _tax_label(proposal) -> str:
    from app.services.proposal_pdf import _percent

    return f"{_tax_name(proposal)} ({_percent(proposal.tax_percent)})"


def _date_text(value) -> str:
    return f"{value:%B} {value.day}, {value.year}" if value else "\u2014"


def _logo_path():
    from app.services.proposal_pdf import _static_root

    path = _static_root() / LOGO_STATIC
    return path if path.is_file() else None


def _scope_table(items, *, detailed):
    cell, head = STYLES["cell"], STYLES["head"]
    if detailed:
        widths = [276, 44, 44, 72, 80]
        header = [Paragraph("Description", head), Paragraph("Qty", head), Paragraph("Unit", head),
                  Paragraph("Unit price", STYLES["head_right"]), Paragraph("Amount", STYLES["head_right"])]
    else:
        widths = [420, 45, 51]
        header = [Paragraph("Description", head), Paragraph("Qty", head), Paragraph("Unit", head)]
    from app.services.proposal_pdf import _qty

    rows = [header]
    for item in items:
        text = _escape(item.customer_description)
        if item.item_type == "Allowance":
            text += " (Allowance)"
        if item.customer_notes:
            text += f"<br/><font color='#59616a'>{_escape(item.customer_notes)}</font>"
        row = [Paragraph(text, cell), Paragraph(_escape(_qty(item.quantity)), cell),
               Paragraph(_escape(item.unit or ""), cell)]
        if detailed:
            row += [Paragraph(_money(item.unit_price), STYLES["cell_right"]),
                    Paragraph(_money(item.extended_price), STYLES["cell_right"])]
        rows.append(row)
    table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT", spaceAfter=15)
    commands = [
        ("BACKGROUND", (0, 0), (-1, 0), CREAM),
        ("LINEBELOW", (0, 0), (-1, 0), 0.7, GOLD),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
    for r in range(1, len(rows)):
        if r % 2 == 0:
            commands.append(("BACKGROUND", (0, r), (-1, r), ZEBRA))
    table.setStyle(TableStyle(commands))
    return table


def _section_height(proposal, section) -> float:
    """A rough height, used only to decide which sections share a page."""
    items = _visible_items(proposal, section)
    height = 16 + 8 + 14
    if section.description:
        height += 12 * (1 + len(str(section.description)) // 100) + 6
    if items:
        height += 18
        for item in items:
            text = str(item.customer_description or "") + str(item.customer_notes or "")
            height += 12.5 * (1 + len(text) // 86) + 5
        height += 15
    return height


def _visible_items(proposal, section):
    from app.services.proposal_pdf import _visible_line_items

    return _visible_line_items(proposal, section)


def _group_sections(proposal, reserve=0.0):
    """Consecutive sections that fit on one page share it (the approved proposal groups its scope this way)."""
    groups, current, used = [], [], 0.0
    for section in proposal.sections:
        height = _section_height(proposal, section)
        if current and used + height > GROUP_CAPACITY:
            groups.append(current)
            current, used = [], 0.0
        current.append(section)
        used += height
    if current:
        groups.append(current)
    return groups, (used + reserve <= GROUP_CAPACITY if groups else True)


def _group_title(group) -> str:
    names = [str(s.name or "").strip() for s in group if str(s.name or "").strip()]
    if not names:
        return "Detailed scope"
    if len(names) == 1:
        title = names[0]
    else:
        lowered = [names[0]] + [n[:1].lower() + n[1:] for n in names[1:]]
        title = ", ".join(lowered[:-1]) + " & " + lowered[-1]
    return title if len(title) <= 40 else (names[0] if len(names[0]) <= 40 else "Detailed scope")


class _TotalCard(Flowable):
    """The cover's total: cream panel, gold rule on top, label, amount, subtotal and tax."""

    height_pt = 122

    def __init__(self, label, amount, detail):
        super().__init__()
        self.label, self.amount, self.detail = label, amount, detail
        self.width, self.height = FRAME_W, self.height_pt

    def wrap(self, availWidth, availHeight):
        return FRAME_W, self.height_pt

    def draw(self):
        c = self.canv
        c.setFillColor(CREAM)
        c.rect(0, 0, FRAME_W, self.height_pt, stroke=0, fill=1)
        c.setStrokeColor(GOLD)
        c.setLineWidth(2)
        c.line(0, self.height_pt, FRAME_W, self.height_pt)
        c.setFillColor(GRAY)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(18, 104, self.label)
        c.setFillColor(NAVY)
        c.setFont("Times-Roman", 34)
        c.drawString(18, 48, self.amount)
        c.setFont("Helvetica", 10)
        c.drawString(18, 14, self.detail)


class _SignOff(Flowable):
    """How the client accepts and signs, and what the secure page looks like. Drawn the same way for every proposal."""

    HEIGHT = 517

    def __init__(self, number, sender="We"):
        super().__init__()
        self.number = number
        self.sender = sender
        self.width, self.height = FRAME_W, self.HEIGHT

    def wrap(self, availWidth, availHeight):
        return FRAME_W, self.HEIGHT

    def draw(self):
        c = self.canv
        number = self.number

        def txt(x, y, s, font="Helvetica", size=10, col=NAVY):
            c.setFillColor(col)
            c.setFont(font, size)
            c.drawString(x - FRAME_X, y - 88, s)

        def rect(x, y, w, h, **kw):
            c.rect(x - FRAME_X, y - 88, w, h, **kw)

        txt(54, 598, f"You can accept proposal {number} online in about a minute. {self.sender} will email you "
                     "a secure link.")
        txt(54, 583, "Proposals are accepted only through that link.")
        txt(54, 548, "How to accept", "Helvetica-Bold", 12)
        steps = [
            ("1", "Open the secure link", "Use the secure link in our email." if self.sender == "We" else f"Use the link in the email from {self.sender}.", ""),
            ("2", "Read and sign", "Read the proposal, tick the box to agree to sign, and type your full name.",
             "Your typed name is your electronic signature."),
            ("3", "Tell us when you will be ready", "Pick the date your project will be ready for us to start, on the "
             "calendar.", f"{self.sender} will then schedule the work and confirm the dates with you."),
        ]
        top, h = 538, 50
        for i, (n, title, d1, d2) in enumerate(steps):
            y0 = top - h * i
            if i % 2 == 0:
                c.setFillColor(CREAM)
                rect(48, y0 - h, 516, h, stroke=0, fill=1)
            txt(62, y0 - 30, n, "Times-Roman", 22, NAVY)
            txt(96, y0 - 20, title, "Helvetica-Bold", 10, NAVY)
            txt(96, y0 - 33, d1, "Helvetica", 9, GRAY)
            if d2:
                txt(96, y0 - 44, d2, "Helvetica", 9, GRAY)
        txt(54, 364, "What happens next", "Helvetica-Bold", 12)
        txt(54, 344, f"{self.sender} will then send the Construction Contract for your electronic signature.")
        txt(54, 320, "What you will see on the secure page", "Helvetica-Bold", 12)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.8)
        rect(54, 92, 300, 214, stroke=1, fill=0)
        rect(70, 272, 11, 11, stroke=1, fill=0)
        txt(90, 274, "I have read the document and I agree to sign.", "Helvetica", 9, NAVY)
        txt(70, 250, "Ready to start on", "Helvetica", 8.5, GRAY)
        rect(70, 226, 268, 18, stroke=1, fill=0)
        txt(76, 232, "Choose a date", "Helvetica", 9, colors.Color(0.6, 0.6, 0.6))
        c.setStrokeColor(NAVY)
        c.setLineWidth(1)
        rect(316, 229, 13, 12, stroke=1, fill=0)
        c.line(316 - FRAME_X, 237 - 88, 329 - FRAME_X, 237 - 88)
        c.line(320 - FRAME_X, 241 - 88, 320 - FRAME_X, 243 - 88)
        c.line(325 - FRAME_X, 241 - 88, 325 - FRAME_X, 243 - 88)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.8)
        txt(70, 206, "Your full name", "Helvetica", 8.5, GRAY)
        rect(70, 182, 268, 18, stroke=1, fill=0)
        c.setFillColor(NAVY)
        rect(70, 142, 118, 26, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(129 - FRAME_X, 151 - 88, "Sign & Accept")
        txt(70, 120, "Decline this proposal", "Helvetica", 8.5, GRAY)
        txt(70, 102, "Example only. Accept on the secure page, not on this printout.", "Helvetica", 7.5, GRAY)


# ------------------------------------------------------------------------------------------------------ the document
def generate_navy_proposal_pdf(proposal, *, valid_until=None, invariant: bool = False,
                               office_copy: bool = False) -> BytesIO:
    """The proposal PDF for ``proposal``, from its snapshot values only.

    ``valid_until`` is the date the client's copy shows; ``invariant`` leaves out the creation time and random id so the
    same content gives the same bytes (the customer estimate frozen for Ben's approval); ``office_copy`` marks every page
    "OFFICE COPY — NOT ISSUED" (a proposal that has not been sent to the client through CalibraytAI).
    """
    from app.services.proposal_pdf import _project_reference, get_proposal_brand_render_context

    brand = get_proposal_brand_render_context(proposal)
    from app.services.brand_profile import brand_logo_filesystem_path, _bundled_approved_logo_path
    from app.services.organizations import DEFAULT_ORGANIZATION_ID

    issuer = brand.customer_facing_name or brand.legal_name or "Your contractor"
    default_company = brand.organization_id == DEFAULT_ORGANIZATION_ID
    address = (brand.address or "").strip() or (OFFICE_ADDRESS if default_company else "")
    number = proposal.proposal_number or ""
    logo = brand_logo_filesystem_path(brand)
    if default_company and brand.has_logo and _bundled_approved_logo_path(brand.logo_sha256):
        logo = _logo_path() or logo
    valid = valid_until or proposal.valid_until
    # The company's own identity (name, phone, email, website) from its brand profile, on every page footer.
    from reportlab.pdfbase.pdfmetrics import stringWidth

    brand_bits = [issuer, getattr(brand, "phone", None),
                  getattr(brand, "email", None), getattr(brand, "website", None)]
    brand_line = "  |  ".join(str(b).strip() for b in brand_bits if b and str(b).strip())
    while brand_line and stringWidth(brand_line, "Helvetica", 8) > 300:
        brand_line = brand_line.rsplit("  |  ", 1)[0] if "  |  " in brand_line else ""

    def chrome(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, 720, 612, 72, stroke=0, fill=1)
        canvas.setFillColor(GOLD)
        canvas.rect(0, 717, 612, 3, stroke=0, fill=1)
        if logo is not None:
            canvas.drawImage(str(logo), 48.4, 728, width=131.19, height=56, mask="auto", preserveAspectRatio=True)
        else:
            canvas.setFillColor(colors.white)
            canvas.setFont("Helvetica-Bold", min(14, 235 / max(1, stringWidth(issuer, "Helvetica-Bold", 1))))
            canvas.drawString(48, 753, issuer)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica", min(9, 259 / max(1, stringWidth(address, "Helvetica", 1))))
        canvas.drawString(305, 753, address)
        if office_copy:
            canvas.setFillColor(GRAY)
            canvas.setFont("Helvetica", 8)
            canvas.drawString(48, 701, OFFICE_COPY_LINE)
        canvas.setStrokeColor(GOLD)
        canvas.setLineWidth(1)
        canvas.line(48, 43, 564, 43)
        canvas.setFillColor(GRAY)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(48, 29, f"{number}  |  Powered by CalibraytAI")
        canvas.drawRightString(564, 29, f"{canvas.getPageNumber():02d}")
        if brand_line:
            canvas.drawRightString(546, 29, brand_line)
        canvas.restoreState()

    buffer = BytesIO()
    doc = BaseDocTemplate(
        buffer, pagesize=letter, title="Construction estimate " + number,
        author=issuer,
        leftMargin=FRAME_X, rightMargin=612 - FRAME_X - FRAME_W, topMargin=792 - FRAME_TOP, bottomMargin=FRAME_BOTTOM,
        **({"invariant": 1} if invariant else {}),
    )
    doc.addPageTemplates([PageTemplate(id="navy", onPage=chrome, frames=[
        Frame(FRAME_X, FRAME_BOTTOM, FRAME_W, FRAME_TOP - FRAME_BOTTOM, leftPadding=0, rightPadding=0, topPadding=0,
              bottomPadding=0, id="body")])])

    story = []
    page_no = [0]

    def titled(eyebrow, title):
        page_no[0] += 1
        return [Paragraph(f"{page_no[0]:02d} / {eyebrow}", STYLES["eyebrow"]), Paragraph(_escape(title), STYLES["title"])]

    # ---- cover
    story.append(Paragraph(f"CONSTRUCTION ESTIMATE / {_escape(number)}", STYLES["eyebrow"]))
    story.append(Paragraph(_escape(f"Prepared for {proposal.client_name}"), STYLES["title"]))
    if proposal.client_company:
        story.append(Paragraph(_escape(proposal.client_company), STYLES["body"]))
    if proposal.client_address:
        story.append(Paragraph(_escape(proposal.client_address), STYLES["body"]))
    contact = " | ".join(str(v) for v in (proposal.client_email, proposal.client_phone) if v)
    if contact:
        story.append(Paragraph(_escape(contact), STYLES["meta"]))
    tax_name = _tax_name(proposal)
    label = f"TOTAL ESTIMATE INCLUDING {tax_name.upper()}" if proposal.show_tax else "TOTAL ESTIMATE"
    detail = f"Subtotal {_money(proposal.subtotal)}"
    if proposal.show_tax:
        detail += f" | {_tax_label(proposal)} {_money(proposal.tax_amount)}"
    story.append(_TotalCard(label, _money(proposal.total), detail))
    story.append(Paragraph("Project information", STYLES["heading"]))
    reference = _project_reference(proposal)
    if reference:
        story.append(Paragraph(_escape(reference), STYLES["body"]))
    if proposal.project_name:
        story.append(Paragraph(_escape(f"Project: {proposal.project_name}"), STYLES["body"]))
    if proposal.project_address and proposal.project_address != proposal.client_address:
        story.append(Paragraph(_escape(f"Site: {proposal.project_address}"), STYLES["body"]))
    estimate_ref = f"Estimate reference: {proposal.estimate_number} / v{proposal.estimate_version_number}"
    if proposal.estimate_version_label:
        estimate_ref += f" \u2014 {proposal.estimate_version_label}"
    story.append(Paragraph(_escape(estimate_ref), STYLES["body"]))
    story.append(Paragraph(_escape(f"Date: {_date_text(proposal.created_at)} | Valid until: {_date_text(valid)}"),
                           STYLES["meta"]))
    for title, field in (("Introduction", proposal.intro_text), ("Scope overview", proposal.scope_intro)):
        if field and str(field).strip():
            story.append(Paragraph(title, STYLES["heading"]))
            story.extend(_paragraphs(field, "lead"))

    # ---- detailed scope, a few sections to a page
    detailed = bool(proposal.show_detailed_pricing)
    groups, summary_fits = _group_sections(proposal, reserve=120.0)
    for group in groups:
        story.append(PageBreak())
        story.extend(titled("DETAILED SCOPE", _group_title(group)))
        for section in group:
            items = _visible_items(proposal, section)
            story.append(Paragraph(_escape(section.name), STYLES["heading_tight" if (items and section.description)
                                                              else "heading"]))
            if items:
                if section.description:
                    story.append(Paragraph(_escape(section.description), STYLES["note"]))
                story.append(_scope_table(items, detailed=detailed))
                if proposal.show_section_totals:
                    story.append(Paragraph(f"Section total: {_money(section.subtotal)}", STYLES["note"]))
            elif section.description:
                story.extend(_paragraphs(section.description, "lead"))
    if not proposal.sections:
        story.append(PageBreak())
        story.extend(titled("DETAILED SCOPE", "Detailed scope"))
        story.append(Paragraph("No priced sections have been added to this proposal yet.", STYLES["note"]))

    # ---- estimate summary
    rows = [("Subtotal", _money(proposal.subtotal))]
    if proposal.show_tax:
        rows.append((_tax_label(proposal), _money(proposal.tax_amount)))
    rows.append(("Grand total", _money(proposal.total)))
    summary = Table(
        [[Paragraph(a, STYLES["row12" if i == len(rows) - 1 else "row10"]),
          Paragraph(b, STYLES["row12" if i == len(rows) - 1 else "row10"])] for i, (a, b) in enumerate(rows)],
        colWidths=[356, 160], hAlign="LEFT", spaceAfter=15)
    summary_style = [("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 8),
                     ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                     ("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), CREAM)]
    summary.setStyle(TableStyle(summary_style))
    if summary_fits:
        story.append(KeepTogether([Paragraph("Estimate summary", STYLES["heading"]), summary]))
    else:
        story.append(PageBreak())
        story.extend(titled("SUMMARY", "Estimate summary"))
        story.append(summary)

    # ---- scope notes (Included / Excluded, clarifications, exclusions, schedule)
    notes = []
    scope = proposal.scope_snapshot
    if scope and scope.get("included"):
        notes.append(Paragraph(_escape(f"Included in {issuer} scope"), STYLES["heading"]))
        notes.append(Paragraph("<br/>".join("&#8226; " + _escape(i["name"]) for i in scope["included"]),
                               STYLES["body"]))
    if scope and scope.get("excluded"):
        notes.append(Paragraph("Excluded / By Others", STYLES["heading"]))
        notes.append(Paragraph("<br/>".join(f"&#8226; <b>{_escape(x['name'])}</b>: {_escape(x['text'])}"
                                            for x in scope["excluded"]), STYLES["body"]))
    for heading, field in (("Clarifications", proposal.clarifications), ("Exclusions", proposal.exclusions),
                           ("Schedule", proposal.schedule_text)):
        if field and str(field).strip():
            notes.append(Paragraph(heading, STYLES["heading"]))
            notes.extend(_paragraphs(field))
    if notes:
        story.append(PageBreak())
        story.extend(titled("NOTES", "Clarifications & scope notes"))
        story.extend(notes)

    # ---- commercial terms
    story.append(PageBreak())
    story.extend(titled("COMMERCIAL TERMS", "Payment & acceptance"))
    if proposal.payment_terms and str(proposal.payment_terms).strip():
        story.append(Paragraph("Payment terms", STYLES["heading"]))
        milestones, others = [], []
        for line in str(proposal.payment_terms).splitlines():
            line = line.strip()
            if not line:
                continue
            m = re.match(r"^(.*?)[\s:\u2013\u2014\-]+(\d{1,3}(?:\.\d+)?\s*%)\s*$", line)
            (milestones if m else others).append(m.groups() if m else line)
        if len(milestones) >= 2:
            rows_ = [[Paragraph("Milestone", STYLES["head"]), Paragraph("Payment", STYLES["head"])]]
            rows_ += [[Paragraph(_escape(a.strip(" :\u2013\u2014-")), STYLES["row10"]),
                       Paragraph(_escape(b.replace(" ", "")), STYLES["row10"])] for a, b in milestones]
            table = Table(rows_, colWidths=[420, 96], hAlign="LEFT", spaceAfter=8)
            commands = [("BACKGROUND", (0, 0), (-1, 0), CREAM), ("LINEBELOW", (0, 0), (-1, 0), 0.7, GOLD),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 1), (-1, -1), 8),
                        ("BOTTOMPADDING", (0, 1), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("TOPPADDING", (0, 0), (-1, 0), 4), ("BOTTOMPADDING", (0, 0), (-1, 0), 4)]
            for r in range(1, len(rows_)):
                if r % 2 == 0:
                    commands.append(("BACKGROUND", (0, r), (-1, r), CREAM))
            table.setStyle(TableStyle(commands))
            story.append(table)
            for line in others:
                story.append(Paragraph(_escape(line), STYLES["note"]))
        else:
            story.extend(_paragraphs(proposal.payment_terms))
    for heading, field in (("Warranty", proposal.warranty_text), ("Acceptance", proposal.acceptance_text)):
        if field and str(field).strip():
            story.append(Paragraph(heading, STYLES["heading"]))
            story.extend(_paragraphs(field))

    # ---- sign-off
    story.append(PageBreak())
    story.extend(titled("SIGN-OFF", "Accept this proposal"))
    # Preserve the approved wording for the original issuer. Approval checks exact PDF bytes.
    story.append(_SignOff(number, issuer if default_company and issuer == "Brayman Construction" else "We"))

    doc.build(story)
    buffer.seek(0)
    return buffer
