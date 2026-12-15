import re
from datetime import datetime
from decimal import Decimal

from app import db
from app.services.organizations import get_current_organization_id

# Notes the platform itself writes on an estimate line to record where a cost or quantity came from: the
# approved-cost hand-off ("Approved contractor cost #7; quantity confirmed by ...") and the calculator
# hand-offs ("...; rule ...; quantity ...; canonical ..."). They are office provenance, not proposal
# wording: a customer never sees them (roles and isolation walk, 20 Oct 2026). Notes a person typed are kept.
# Guided Estimating (23 Oct 2026): the labour-hours note (it names the company labour rate) and the guided manual
# cost-line note are office provenance too, so no rate reaches a customer document.
_PROVENANCE_NOTE = re.compile(
    r"^Approved contractor cost #\d+; quantity confirmed by |; rule [^;]*; quantity [^;]*; canonical "
    r"|^(?:Company labour rate|Project (?:labour )?rate) [-0-9.]+ per hour"
    r"|^Manual entry by .+: no CalibraytAI calculator covers this cost\.$"
    r"|^Allowance approved by ",
)
# Joel's decision (24 Oct 2026): internal labour rates and internal costing notes never reach a customer document
# (proposal page and PDF, the customer's proposal link, change orders). A note that talks about rates, wages, costs,
# margin, markup, overhead or supplier/wholesale prices is the contractor's internal costing record: it stays on the
# estimate line (and the internal cost estimate) and is left off everything the customer sees. Customer wording
# ("Includes two coats of stain on the railing") is still shown.
_INTERNAL_COSTING_NOTE = re.compile(
    r"\b(?:labou?r\s+rates?|rates?|hourly|per\s+(?:man[-\s]?)?hours?|wages?|cost|costs|costing|costed|margins?"
    r"|mark-?ups?|overheads?|profit|wholesale|net\s+price|supplier(?:'s)?\s+prices?|dealer\s+prices?"
    r"|our\s+price|internal)\b"
    r"|/\s*(?:hr|hrs|h|hour|man[-\s]?hours?)\b"
    r"|\$\s*[0-9][0-9,]*(?:\.[0-9]+)?\s*(?:/|per\b|an?\s+hour\b)",
    re.IGNORECASE,
)


def is_internal_costing_note(note) -> bool:
    """True for the platform's provenance notes and for any note carrying internal rates or costing."""
    text = (note or "").strip()
    return bool(text and (_PROVENANCE_NOTE.search(text) or _INTERNAL_COSTING_NOTE.search(text)))


def customer_line_note(note):
    """The line note a customer may see: None for provenance notes and internal costing notes."""
    text = (note or "").strip()
    if not text or is_internal_costing_note(text):
        return None
    return text


_INTERNAL_TRAVEL_RE = re.compile(
    r"\b(?:vehicle\s+travel|paid\s+travel\s+time|round\s+trips?)\b|GE-PASSTHROUGH",
    re.IGNORECASE,
)
_COSTING_TAIL_RE = re.compile(
    r",?\s*(?:at\s+\d{4}\s+CRA\s+rate\s*)?\$[\d,]+(?:\.\d+)?.*$",
    re.IGNORECASE,
)
_SUPPLIER_BEFORE_PRICE_RE = re.compile(
    r",\s*[A-Z][A-Za-z0-9&'.\-\s]{1,40}(?=,\s*\$[\d,])",
)
_CREW_IN_PARENS_RE = re.compile(
    r"\(\s*\d+\s*(?:men|man|crew|workers?)\s*,\s*([^)]+)\)",
    re.IGNORECASE,
)
_CREW_ONLY_PARENS_RE = re.compile(
    r"\s*\(\s*\d+\s*(?:men|man|crew|workers?)\b[^)]*\)",
    re.IGNORECASE,
)
_CALC_PARENS_RE = re.compile(
    r"\s*\([^)]*(?:\bwaste\b|\bsq\s*ft\b|\bstaples/\w+|\bround\s+trips?\b|\bestimated\s+\d+\s+bags?\b)[^)]*\)",
    re.IGNORECASE,
)
_LABOUR_PREFIX_RE = re.compile(r"^\s*labour\s*[—–\-:]\s*", re.IGNORECASE)


def is_internal_travel_line(line) -> bool:
    """True for internal travel/mileage/pass-through lines that never appear as customer scope or pricing rows."""
    code = getattr(line, "code", None) or ""
    desc = getattr(line, "description", None) or ""
    return bool(_INTERNAL_TRAVEL_RE.search(code) or _INTERNAL_TRAVEL_RE.search(desc))


def customer_line_description(description) -> str:
    """Sanitize a line description for customer-facing scope, preview, and PDF tables."""
    text = (description or "").strip()
    if not text:
        return ""
    text = _SUPPLIER_BEFORE_PRICE_RE.sub("", text)
    text = _COSTING_TAIL_RE.sub("", text)
    text = _CALC_PARENS_RE.sub("", text)
    text = _CREW_IN_PARENS_RE.sub(r"(\1)", text)
    text = _CREW_ONLY_PARENS_RE.sub("", text)
    text = _LABOUR_PREFIX_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,;:-—–")
    return text

PROPOSAL_STATUSES = (
    "Draft",
    "Ready",
    "Issued",
    "Accepted",
    "Rejected",
    "Expired",
    "Cancelled",
    "Superseded",
)


class ProposalTemplate(db.Model):
    __tablename__ = "proposal_templates"
    __table_args__ = (
        db.UniqueConstraint(
            "organization_id",
            "name",
            name="uq_proposal_templates_org_name",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.String(50),
        db.ForeignKey("organizations.id"),
        nullable=False,
        default=get_current_organization_id,
        index=True,
    )
    name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text)
    company_name = db.Column(db.String(180))
    company_address = db.Column(db.String(255))
    company_phone = db.Column(db.String(50))
    company_email = db.Column(db.String(150))
    company_website = db.Column(db.String(180))
    logo_path = db.Column(db.String(255))
    primary_color = db.Column(db.String(20))
    accent_color = db.Column(db.String(20))
    default_intro_text = db.Column(db.Text)
    default_scope_intro = db.Column(db.Text)
    default_exclusions = db.Column(db.Text)
    default_clarifications = db.Column(db.Text)
    default_schedule_text = db.Column(db.Text)
    default_payment_terms = db.Column(db.Text)
    default_warranty_text = db.Column(db.Text)
    default_acceptance_text = db.Column(db.Text)
    show_detailed_pricing = db.Column(db.Boolean, nullable=False, default=True)
    show_section_totals = db.Column(db.Boolean, nullable=False, default=True)
    show_allowances = db.Column(db.Boolean, nullable=False, default=True)
    show_tax = db.Column(db.Boolean, nullable=False, default=True)
    is_default = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    organization = db.relationship("Organization", back_populates="proposal_templates")
    proposals = db.relationship("Proposal", back_populates="proposal_template")

    def __repr__(self):
        return f"<ProposalTemplate {self.name}>"


class Proposal(db.Model):
    __tablename__ = "proposals"
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_proposals_organization_id",
            ondelete="RESTRICT",
        ),
        db.UniqueConstraint(
            "organization_id",
            "proposal_number",
            name="uq_proposals_org_proposal_number",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.String(50),
        nullable=False,
        index=True,
    )
    proposal_number = db.Column(db.String(50), nullable=False)
    estimate_id = db.Column(
        db.Integer,
        db.ForeignKey("estimates.id", ondelete="SET NULL"),
        nullable=True,
    )
    estimate_version_id = db.Column(
        db.Integer,
        db.ForeignKey("estimate_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    proposal_template_id = db.Column(
        db.Integer,
        db.ForeignKey("proposal_templates.id"),
        nullable=False,
    )
    title = db.Column(db.String(180), nullable=False)
    status = db.Column(db.String(50), nullable=False, default="Draft")

    client_name = db.Column(db.String(150), nullable=False)
    client_company = db.Column(db.String(150))
    client_address = db.Column(db.String(255))
    client_email = db.Column(db.String(150))
    client_phone = db.Column(db.String(50))

    project_name = db.Column(db.String(180), nullable=False)
    project_address = db.Column(db.String(255))

    estimate_number = db.Column(db.String(50), nullable=False)
    estimate_version_number = db.Column(db.Integer, nullable=False)
    estimate_version_label = db.Column(db.String(100))

    subtotal = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    overhead_percent = db.Column(
        db.Numeric(8, 2),
        nullable=False,
        default=Decimal("0"),
    )
    profit_percent = db.Column(
        db.Numeric(8, 2),
        nullable=False,
        default=Decimal("0"),
    )
    tax_percent = db.Column(
        db.Numeric(8, 2),
        nullable=False,
        default=Decimal("0"),
    )
    overhead_amount = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=Decimal("0"),
    )
    profit_amount = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=Decimal("0"),
    )
    tax_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    total = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))

    intro_text = db.Column(db.Text)
    scope_intro = db.Column(db.Text)
    exclusions = db.Column(db.Text)
    clarifications = db.Column(db.Text)
    schedule_text = db.Column(db.Text)
    payment_terms = db.Column(db.Text)
    warranty_text = db.Column(db.Text)
    acceptance_text = db.Column(db.Text)
    # The governed scope at creation (30 Oct 2026): what is included in Brayman's price and what is excluded and by
    # whom, from the same work-package selections as the price. None for estimates not governed by selected work.
    scope_snapshot_json = db.Column(db.Text, nullable=True)

    show_detailed_pricing = db.Column(db.Boolean, nullable=False, default=True)
    show_section_totals = db.Column(db.Boolean, nullable=False, default=True)
    show_allowances = db.Column(db.Boolean, nullable=False, default=True)
    show_tax = db.Column(db.Boolean, nullable=False, default=True)

    valid_until = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
    issued_at = db.Column(db.DateTime)

    organization = db.relationship("Organization", foreign_keys=[organization_id])
    estimate = db.relationship("Estimate", backref="proposals")
    estimate_version = db.relationship("EstimateVersion", backref="proposals")
    proposal_template = db.relationship(
        "ProposalTemplate",
        back_populates="proposals",
    )
    sections = db.relationship(
        "ProposalSection",
        back_populates="proposal",
        cascade="all, delete-orphan",
        order_by="ProposalSection.sort_order, ProposalSection.id",
    )
    brand_snapshot = db.relationship(
        "ProposalBrandSnapshot",
        back_populates="proposal",
        uselist=False,
    )

    @property
    def scope_snapshot(self):
        """{"included": [...], "excluded": [...]} as frozen at creation, or None."""
        if not self.scope_snapshot_json:
            return None
        import json

        return json.loads(self.scope_snapshot_json)

    def __repr__(self):
        return f"<Proposal {self.proposal_number}>"


class ProposalSection(db.Model):
    __tablename__ = "proposal_sections"

    id = db.Column(db.Integer, primary_key=True)
    proposal_id = db.Column(
        db.Integer,
        db.ForeignKey("proposals.id"),
        nullable=False,
    )
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    name = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text)
    subtotal = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))

    proposal = db.relationship("Proposal", back_populates="sections")
    line_items = db.relationship(
        "ProposalLineItem",
        back_populates="section",
        cascade="all, delete-orphan",
        order_by="ProposalLineItem.sort_order, ProposalLineItem.id",
    )

    def __repr__(self):
        return f"<ProposalSection {self.name}>"


class ProposalLineItem(db.Model):
    __tablename__ = "proposal_line_items"

    id = db.Column(db.Integer, primary_key=True)
    proposal_section_id = db.Column(
        db.Integer,
        db.ForeignKey("proposal_sections.id"),
        nullable=False,
    )
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    source_line_item_id = db.Column(
        db.Integer,
        db.ForeignKey("estimate_line_items.id", ondelete="SET NULL"),
        nullable=True,
    )
    item_type = db.Column(db.String(50), nullable=False)
    description = db.Column(db.String(255), nullable=False)
    quantity = db.Column(
        db.Numeric(12, 4),
        nullable=False,
        default=Decimal("1"),
    )
    unit = db.Column(db.String(50), nullable=False)
    unit_cost = db.Column(
        db.Numeric(14, 4),
        nullable=False,
        default=Decimal("0"),
    )
    unit_price = db.Column(
        db.Numeric(14, 4),
        nullable=False,
        default=Decimal("0"),
    )
    markup_percent = db.Column(
        db.Numeric(8, 2),
        nullable=False,
        default=Decimal("0"),
    )
    extended_cost = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=Decimal("0"),
    )
    extended_price = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=Decimal("0"),
    )
    notes = db.Column(db.Text)

    section = db.relationship("ProposalSection", back_populates="line_items")

    @property
    def customer_notes(self):
        return customer_line_note(self.notes)

    @property
    def customer_description(self):
        return customer_line_description(self.description)

    @property
    def is_customer_visible_line(self):
        return not is_internal_travel_line(self)

    def __repr__(self):
        return f"<ProposalLineItem {self.description}>"
