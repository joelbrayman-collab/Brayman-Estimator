from datetime import datetime
from decimal import Decimal

from app import db

CHANGE_ORDER_STATUSES = (
    "Draft",
    "Pending Approval",
    "Approved",
    "Rejected",
    "Invoiced",
    "Cancelled",
)

OPEN_CHANGE_ORDER_STATUSES = frozenset(
    {
        "Draft",
        "Pending Approval",
    }
)


class ChangeOrder(db.Model):
    __tablename__ = "change_orders"
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_change_orders_organization_id",
            ondelete="RESTRICT",
        ),
        db.UniqueConstraint(
            "organization_id",
            "number",
            name="uq_change_orders_org_number",
        ),
        db.CheckConstraint(
            "approved_internal_direct_cost IS NULL OR "
            "approved_internal_direct_cost >= 0",
            name="ck_change_orders_approved_internal_direct_cost_non_negative",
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
    estimate_version_id = db.Column(
        db.Integer,
        db.ForeignKey("estimate_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    number = db.Column(db.String(50), nullable=False)
    title = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text)
    reason = db.Column(db.Text)
    status = db.Column(db.String(50), nullable=False, default="Draft")
    requested_by = db.Column(db.String(150))
    requested_date = db.Column(db.Date)
    approved_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )
    subtotal = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    markup_percent = db.Column(
        db.Numeric(8, 2),
        nullable=False,
        default=Decimal("0"),
    )
    markup = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    # Share of the change order price (before tax) that Brayman absorbs instead of charging the customer.
    absorbed_percent = db.Column(db.Numeric(8, 2), nullable=False, default=Decimal("0"), server_default="0")
    absorbed_amount = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"), server_default="0")
    tax_percent = db.Column(
        db.Numeric(8, 2),
        nullable=False,
        default=Decimal("0"),
    )
    tax = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    total = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    approved_internal_direct_cost = db.Column(
        db.Numeric(14, 2),
        nullable=True,
    )
    notes = db.Column(db.Text)
    pricing_snapshot_id = db.Column(
        db.Integer,
        db.ForeignKey("estimate_pricing_snapshots.id"),
        nullable=True,
        index=True,
    )
    pricing_override_reason = db.Column(db.Text, nullable=True)
    pricing_override_by = db.Column(db.String(150), nullable=True)

    organization = db.relationship("Organization", foreign_keys=[organization_id])
    project = db.relationship("Project", back_populates="change_orders")
    estimate_version = db.relationship("EstimateVersion", backref="change_orders")
    pricing_snapshot = db.relationship("EstimatePricingSnapshot")
    items = db.relationship(
        "ChangeOrderItem",
        back_populates="change_order",
        cascade="all, delete-orphan",
        order_by="ChangeOrderItem.sort_order, ChangeOrderItem.id",
    )

    def __repr__(self):
        return f"<ChangeOrder {self.number}>"


class ChangeOrderItem(db.Model):
    __tablename__ = "change_order_items"

    id = db.Column(db.Integer, primary_key=True)
    change_order_id = db.Column(
        db.Integer,
        db.ForeignKey("change_orders.id"),
        nullable=False,
    )
    description = db.Column(db.String(255), nullable=False)
    quantity = db.Column(
        db.Numeric(12, 4),
        nullable=False,
        default=Decimal("1"),
    )
    unit = db.Column(db.String(50), nullable=False, default="ea")
    unit_price = db.Column(
        db.Numeric(14, 4),
        nullable=False,
        default=Decimal("0"),
    )
    total = db.Column(db.Numeric(14, 2), nullable=False, default=Decimal("0"))
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    # Change control by work package (30 Oct 2026): the package the change belongs to (plain integer).
    guided_stage_id = db.Column(db.Integer, nullable=True, index=True)
    # The cost type (ruling 4, 2 Nov 2026): labour, material, subcontract, equipment, delivery, other or passthrough,
    # priced by the same engine rules as the estimate. None: unclassified (the generic change-order rule).
    cost_kind = db.Column(db.String(20), nullable=True)

    change_order = db.relationship("ChangeOrder", back_populates="items")

    def __repr__(self):
        return f"<ChangeOrderItem {self.description}>"


class ChangeOrderCostDecision(db.Model):
    """What was decided about a recorded project cost when it was offered to a change order (10 Dec 2026).

    One row per recorded cost: included (it became a line on the change order) or excluded (set aside).
    A cost with a row is never offered again, so an invoice cannot be added twice.
    """

    __tablename__ = "change_order_cost_decisions"
    __table_args__ = (db.UniqueConstraint("actual_id", name="uq_change_order_cost_decisions_actual_id"),)

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True)
    change_order_id = db.Column(db.Integer, db.ForeignKey("change_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    actual_id = db.Column(db.Integer, db.ForeignKey("project_direct_cost_actuals.id", ondelete="RESTRICT"), nullable=False)
    decision = db.Column(db.String(10), nullable=False)  # "included" or "excluded"
    decided_by = db.Column(db.String(150), nullable=False)
    decided_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
