from datetime import datetime
from decimal import Decimal

from app import db

ESTIMATE_STATUSES = (
    "Draft",
    "In Review",
    "Issued",
    "Accepted",
    "Rejected",
    "Superseded",
    "Archived",
)

ESTIMATE_VERSION_STATUSES = (
    "Draft",
    "In Review",
    "Issued",
    "Accepted",
    "Rejected",
    "Superseded",
)

AUTO_LOCK_VERSION_STATUSES = frozenset(
    {
        "Issued",
        "Accepted",
        "Rejected",
        "Superseded",
    }
)

LINE_TYPES = (
    "Cost Item",
    "Assembly",
    "Custom",
    "Allowance",
)


class Estimate(db.Model):
    __tablename__ = "estimates"
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["current_version_id"],
            ["estimate_versions.id"],
            name="fk_estimates_current_version_id",
            use_alter=True,
        ),
        db.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_estimates_organization_id",
            ondelete="RESTRICT",
        ),
        db.UniqueConstraint(
            "organization_id",
            "estimate_number",
            name="uq_estimates_org_estimate_number",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.String(50),
        nullable=False,
        index=True,
    )
    project_id = db.Column(
        db.Integer,
        db.ForeignKey("projects.id"),
        nullable=False,
    )
    estimate_number = db.Column(db.String(50), nullable=False)
    title = db.Column(db.String(180), nullable=False)
    status = db.Column(db.String(50), nullable=False, default="Draft")
    current_version_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    organization = db.relationship("Organization", foreign_keys=[organization_id])
    project = db.relationship("Project", back_populates="estimates")
    versions = db.relationship(
        "EstimateVersion",
        back_populates="estimate",
        cascade="all, delete-orphan",
        order_by="desc(EstimateVersion.version_number)",
        foreign_keys="EstimateVersion.estimate_id",
    )
    current_version = db.relationship(
        "EstimateVersion",
        foreign_keys=[current_version_id],
        post_update=True,
        uselist=False,
    )

    def __repr__(self):
        return f"<Estimate {self.estimate_number}>"


class EstimateVersion(db.Model):
    __tablename__ = "estimate_versions"
    __table_args__ = (
        db.UniqueConstraint(
            "estimate_id",
            "version_number",
            name="uq_estimate_versions_estimate_id_version_number",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    estimate_id = db.Column(
        db.Integer,
        db.ForeignKey("estimates.id"),
        nullable=False,
    )
    commercial_context_id = db.Column(
        db.Integer,
        db.ForeignKey("project_commercial_contexts.id"),
        nullable=True,
        index=True,
    )
    pricing_policy_override_id = db.Column(
        db.Integer,
        db.ForeignKey("organization_pricing_policies.id"),
        nullable=True,
        index=True,
    )
    pricing_override_reason = db.Column(db.Text, nullable=True)
    pricing_override_by = db.Column(db.String(150), nullable=True)
    # Project labour rate and target gross margin (Joel, 30 Oct 2026; app/services/estimate_economics.py): captured
    # from the company defaults when the version is created and changed by the estimator. NULL on versions made
    # before; those keep resolving as they did.
    labour_rate = db.Column(db.Numeric(10, 2), nullable=True)
    labour_rate_reason = db.Column(db.Text, nullable=True)
    target_gross_margin = db.Column(db.Numeric(10, 6), nullable=True)  # a fraction: 0.15 is 15 %
    # Winter job (Joel, 30 Oct 2026; Paulusse REV3). Stored with the version, so an approved version keeps the values
    # it was approved with. Off: no adjustment. On: every labour line's hours rise by the winter time increase, and
    # propane per crew day x the winter-adjusted crew days is carried in general conditions.
    winter_job = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    winter_time_increase_percent = db.Column(db.Numeric(6, 2), nullable=False, default=Decimal("20"),
                                             server_default="20")
    propane_per_crew_day = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("35.00"),
                                     server_default="35.00")
    hours_per_crew_day = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("8"), server_default="8")
    default_crew_size = db.Column(db.Integer, nullable=False, default=2, server_default="2")
    target_gross_margin_reason = db.Column(db.Text, nullable=True)
    # The pricing method this version is priced with, captured when it is created (2 Nov 2026). None: an estimate
    # made before pricing methods were recorded, priced as it always was (pricing_engine.version_pricing_method).
    pricing_method = db.Column(db.String(40), nullable=True)
    # Per-package pricing decisions on this version (Joel, 2 Nov 2026: "change it on the fly"): a client budget /
    # fixed price per work package, as JSON keyed by package (app/services/package_scenario.py). None: none set.
    package_pricing_json = db.Column(db.Text, nullable=True)
    # The company pricing rules (subcontract, equipment, delivery, other, unclassified) captured when the version is
    # created, so a later company change never silently re-prices it (ruling 5, 2 Nov 2026). None: an older version.
    pricing_rules_json = db.Column(db.Text, nullable=True)
    version_number = db.Column(db.Integer, nullable=False)
    version_label = db.Column(db.String(100))
    revision_reason = db.Column(db.Text)
    status = db.Column(db.String(50), nullable=False, default="Draft")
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
    total = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    is_locked = db.Column(db.Boolean, nullable=False, default=False)
    # Estimate sign-off (Joel, 17 Oct 2026): the estimator approves the estimate,
    # which locks it; its proposal is built from it automatically.
    signed_off_at = db.Column(db.DateTime, nullable=True)
    signed_off_by_user_id = db.Column(db.Integer, nullable=True)  # users.id (no FK: added by ALTER TABLE)
    signed_off_by_name = db.Column(db.String(160), nullable=True)
    # This version's own record of which work packages are in Brayman's price, who does the excluded work and the
    # shared rule (30 Oct 2026). A change on a later version never changes this one. None: nothing was excluded.
    scope_state_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    estimate = db.relationship(
        "Estimate",
        back_populates="versions",
        foreign_keys=[estimate_id],
    )
    commercial_context = db.relationship(
        "ProjectCommercialContext",
        back_populates="estimate_versions",
    )
    pricing_policy_override = db.relationship(
        "OrganizationPricingPolicy",
        foreign_keys=[pricing_policy_override_id],
    )
    sections = db.relationship(
        "EstimateSection",
        back_populates="estimate_version",
        cascade="all, delete-orphan",
        order_by="EstimateSection.sort_order, EstimateSection.id",
    )

    @property
    def display_label(self):
        label = self.version_label or "Untitled"
        return f"v{self.version_number} — {label}"

    @property
    def overhead_amount(self):
        subtotal = Decimal(self.subtotal or 0)
        percent = Decimal(self.overhead_percent or 0)
        return (subtotal * percent / Decimal("100")).quantize(Decimal("0.01"))

    @property
    def profit_amount(self):
        subtotal = Decimal(self.subtotal or 0)
        overhead = self.overhead_amount
        percent = Decimal(self.profit_percent or 0)
        return ((subtotal + overhead) * percent / Decimal("100")).quantize(
            Decimal("0.01")
        )

    @property
    def tax_amount(self):
        taxable = (
            Decimal(self.subtotal or 0) + self.overhead_amount + self.profit_amount
        )
        percent = Decimal(self.tax_percent or 0)
        return (taxable * percent / Decimal("100")).quantize(Decimal("0.01"))

    def __repr__(self):
        return f"<EstimateVersion {self.estimate_id}v{self.version_number}>"


class EstimateSection(db.Model):
    __tablename__ = "estimate_sections"

    id = db.Column(db.Integer, primary_key=True)
    estimate_version_id = db.Column(
        db.Integer,
        db.ForeignKey("estimate_versions.id"),
        nullable=False,
    )
    name = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    subtotal = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    # Durable link to the governed work package (or its part) that owns this section (30 Oct 2026). Replaces the
    # fragile name match; None for sections not governed by selected work (manual or legacy estimates).
    guided_stage_id = db.Column(db.Integer, db.ForeignKey("guided_estimate_stages.id", ondelete="RESTRICT", use_alter=True),
                                nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    estimate_version = db.relationship("EstimateVersion", back_populates="sections")
    guided_stage = db.relationship("GuidedEstimateStage", foreign_keys=[guided_stage_id])
    line_items = db.relationship(
        "EstimateLineItem",
        back_populates="section",
        cascade="all, delete-orphan",
        order_by="EstimateLineItem.sort_order, EstimateLineItem.id",
    )

    def __repr__(self):
        return f"<EstimateSection {self.name}>"


class EstimateLineItem(db.Model):
    __tablename__ = "estimate_line_items"

    id = db.Column(db.Integer, primary_key=True)
    estimate_section_id = db.Column(
        db.Integer,
        db.ForeignKey("estimate_sections.id"),
        nullable=False,
    )
    line_type = db.Column(db.String(50), nullable=False)
    cost_item_id = db.Column(
        db.Integer,
        db.ForeignKey("cost_items.id"),
        nullable=True,
    )
    assembly_id = db.Column(
        db.Integer,
        db.ForeignKey("assemblies.id"),
        nullable=True,
    )
    code = db.Column(db.String(50))
    description = db.Column(db.String(255), nullable=False)
    # Labour lines (30 Oct 2026): the hours entered before a winter adjustment (None: quantity is the entered hours)
    # and the crew size that turns hours into crew days.
    base_quantity = db.Column(db.Numeric(12, 4), nullable=True)
    crew_size = db.Column(db.Integer, nullable=True)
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
    waste_percent = db.Column(
        db.Numeric(8, 2),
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
    sell_price = db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=Decimal("0"),
    )
    notes = db.Column(db.Text)
    costing_source_kind = db.Column(db.String(40), nullable=True)
    # An allowance's pricing treatment (ruling 2): PASS_THROUGH (at cost, no markup) or PRICED (the material rule).
    # None on an allowance means PASS_THROUGH. PROFIT_INCLUDED fixes a selected subcontract sale.
    pricing_treatment = db.Column(db.String(20), nullable=True)
    library_unit_cost_reference = db.Column(db.Numeric(14, 4), nullable=True)
    costing_override_reason = db.Column(db.Text, nullable=True)
    costing_override_by = db.Column(db.String(150), nullable=True)
    costing_override_at = db.Column(db.DateTime, nullable=True)
    contractor_cost_approval_id = db.Column(
        db.Integer,
        db.ForeignKey("contractor_cost_approvals.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    section = db.relationship("EstimateSection", back_populates="line_items")
    cost_item = db.relationship("CostItem", backref="estimate_line_items")
    assembly = db.relationship("Assembly", backref="estimate_line_items")
    contractor_cost_approval = db.relationship("ContractorCostApproval")

    def __repr__(self):
        return f"<EstimateLineItem {self.description}>"
