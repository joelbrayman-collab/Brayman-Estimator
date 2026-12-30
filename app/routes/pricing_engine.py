"""Office routes for Organization-Calibrated Pricing Engine (FG-009)."""

import re
from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from app import db
from app.models.pricing_engine import (
    CONTINGENCY_PRICING_TREATMENTS,
    CONTINGENCY_VISIBILITIES,
    OVERHEAD_TREATMENTS,
    PRICING_METHODS,
    PROFIT_TREATMENTS,
    EstimatePricingSnapshot,
)
from app.services.auth import signed_in_approver
from app.services.organizations import get_current_organization_id
from app.services.pricing_engine import (
    PricingEngineError,
    apply_resolved_pricing_to_version,
    approve_pricing_policy,
    create_pricing_policy,
    get_pricing_policy_for_org,
    list_pricing_policies,
    policy_rules,
    set_default_pricing_policy,
    supersede_pricing_policy,
    withdraw_pricing_policy,
)

pricing_engine_bp = Blueprint("pricing_engine", __name__, url_prefix="/pricing-engine")


def _actor():
    return signed_in_approver()


def _policy_or_404(policy_id):
    try:
        return get_pricing_policy_for_org(policy_id)
    except PricingEngineError:
        abort(404)


def _percent(rate):
    value = rate * 100
    return f"{value:.2f}" if value == round(value, 2) else f"{value:.4f}".rstrip("0")


def _current_defaults():
    from app.services.company_claim import claim_company
    from app.services.estimate_economics import company_defaults

    org = get_current_organization_id()
    claim_company(org)
    policy = company_defaults(org)["pricing_policy"]
    if policy is None or request.form.get("seen_policy") != str(policy.id):
        db.session.rollback()
        flash("Company pricing changed since this page opened. Check the current rates before trying again.", "error")
        return False
    return True


@pricing_engine_bp.route("/")
def index():
    org_id = get_current_organization_id()
    policies = list_pricing_policies(org_id)
    from app.services.estimate_economics import company_defaults

    return render_template(
        "pricing_engine/index.html",
        organization_id=org_id,
        policies=policies,
        percent=_percent,
        company_defaults=company_defaults(org_id),
    )


@pricing_engine_bp.route("/default-margin", methods=["POST"])
def set_default_margin():
    """Company default target gross margin in one step (Joel, 30 Oct 2026): new estimates take it."""
    from app.services.estimate_economics import EstimateEconomicsError, set_company_default_margin

    try:
        if not _current_defaults():
            return redirect(url_for("pricing_engine.index"))
        policy = set_company_default_margin(request.form.get("margin_percent", ""), actor=_actor(),
                                            reason=request.form.get("reason", ""),
                                            organization_id=get_current_organization_id())
        db.session.commit()
        label = "margin on materials" if policy.method == "LABOUR_AT_RATE_MATERIAL_MARGIN" else "target gross margin"
        flash(f"Company default {label} is now {_percent(policy.target_gross_margin)}%. "
              "New estimates use it; existing estimates keep their own margin.", "success")
    except EstimateEconomicsError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return index(), 400
    return redirect(url_for("pricing_engine.index"))


@pricing_engine_bp.route("/pricing-rules", methods=["POST"])
def set_pricing_rules():
    """The company's pricing rules by cost type (Joel's rulings, 2 Nov 2026): subcontract, equipment, delivery and
    other direct cost markups (Brayman: 0 %) and the generic rule for unclassified change-order items."""
    from app.services.estimate_economics import RULE_LABELS, EstimateEconomicsError, set_company_pricing_rules

    try:
        if not _current_defaults():
            return redirect(url_for("pricing_engine.index"))
        set_company_pricing_rules({k: request.form.get(k, "") for k in RULE_LABELS if k in request.form},
                                  actor=_actor(), reason=request.form.get("reason", ""),
                                  organization_id=get_current_organization_id())
        db.session.commit()
        flash("Company pricing rules saved. New estimates use them; existing estimates keep the rules they were "
              "made with.", "success")
    except EstimateEconomicsError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return index(), 400
    return redirect(url_for("pricing_engine.index"))


def _draft_rate(key, *, fraction=False):
    """Keep existing decimal rates. Convert only an explicitly marked percent."""
    raw = request.form.get(key, "").strip()
    if not raw:
        return None
    text = raw.removesuffix("%").strip()
    if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", text):
        raise PricingEngineError("Check the rates. Enter a number such as 15% and use a period for decimals.")
    value = Decimal(text)
    if fraction and raw.endswith("%"):
        # Shift exactly without rounding before validating storage precision.
        parts = value.as_tuple()
        return Decimal((parts.sign, parts.digits, parts.exponent - 2))
    return value


@pricing_engine_bp.route("/policies/new", methods=["GET", "POST"])
def create_policy():
    if request.method == "POST":
        try:
            vis = request.form.get("contingency_visibility") or "UNSPECIFIED"
            treatment = request.form.get("contingency_pricing_treatment") or None
            policy = create_pricing_policy(
                policy_code=request.form.get("policy_code"),
                method=request.form.get("method"),
                actor=_actor(),
                target_gross_margin=_draft_rate("target_gross_margin", fraction=True),
                markup_rate=_draft_rate("markup_rate", fraction=True),
                stack_overhead_percent=_draft_rate("stack_overhead_percent"),
                stack_profit_percent=_draft_rate("stack_profit_percent"),
                overhead_treatment=request.form.get("overhead_treatment") or "UNSPECIFIED",
                profit_treatment=request.form.get("profit_treatment") or "UNSPECIFIED",
                contingency_source=request.form.get("contingency_source"),
                contingency_visibility=vis,
                contingency_pricing_treatment=treatment if vis == "CUSTOMER_PRICED" else None,
                contingency_rate=_draft_rate("contingency_rate", fraction=True),
                tax_jurisdiction=request.form.get("tax_jurisdiction"),
                tax_percent=_draft_rate("tax_percent"),
                provenance=request.form.get("provenance"),
                subcontract_markup_rate=_draft_rate("subcontract_markup_rate", fraction=True),
            )
            db.session.commit()
            flash("Draft pricing policy created.", "success")
            return redirect(url_for("pricing_engine.policy_detail", policy_id=policy.id))
        except PricingEngineError as exc:
            flash(str(exc), "error")
    return render_template(
        "pricing_engine/policy_form.html",
        methods=PRICING_METHODS,
        overhead_treatments=OVERHEAD_TREATMENTS,
        profit_treatments=PROFIT_TREATMENTS,
        visibilities=CONTINGENCY_VISIBILITIES,
        treatments=CONTINGENCY_PRICING_TREATMENTS,
    )


@pricing_engine_bp.route("/policies/<int:policy_id>")
def policy_detail(policy_id):
    policy = _policy_or_404(policy_id)
    return render_template("pricing_engine/policy_detail.html", policy=policy, rules=policy_rules(policy))


@pricing_engine_bp.route("/policies/<int:policy_id>/approve", methods=["POST"])
def approve_policy(policy_id):
    try:
        approve_pricing_policy(policy_id, actor=_actor())
        db.session.commit()
        flash("Policy approved.", "success")
    except PricingEngineError as exc:
        flash(str(exc), "error")
    return redirect(url_for("pricing_engine.policy_detail", policy_id=policy_id))


@pricing_engine_bp.route("/policies/<int:policy_id>/default", methods=["POST"])
def set_default(policy_id):
    try:
        set_default_pricing_policy(policy_id, actor=_actor())
        db.session.commit()
        flash("Organization default policy updated.", "success")
    except PricingEngineError as exc:
        flash(str(exc), "error")
    return redirect(url_for("pricing_engine.policy_detail", policy_id=policy_id))


@pricing_engine_bp.route("/policies/<int:policy_id>/withdraw", methods=["POST"])
def withdraw_policy(policy_id):
    try:
        withdraw_pricing_policy(policy_id, actor=_actor())
        db.session.commit()
        flash("Policy withdrawn.", "success")
    except PricingEngineError as exc:
        flash(str(exc), "error")
    return redirect(url_for("pricing_engine.policy_detail", policy_id=policy_id))


@pricing_engine_bp.route("/policies/<int:policy_id>/supersede", methods=["POST"])
def supersede_policy(policy_id):
    try:
        new_policy = supersede_pricing_policy(policy_id, actor=_actor())
        db.session.commit()
        flash("Policy saved as a new draft version.", "success")
        return redirect(url_for("pricing_engine.policy_detail", policy_id=new_policy.id))
    except PricingEngineError as exc:
        flash(str(exc), "error")
        return redirect(url_for("pricing_engine.policy_detail", policy_id=policy_id))


@pricing_engine_bp.route("/snapshots/<int:snapshot_id>")
def snapshot_detail(snapshot_id):
    org_id = get_current_organization_id()
    snapshot = EstimatePricingSnapshot.query.filter_by(
        id=snapshot_id, organization_id=org_id
    ).first()
    if (snapshot is None or snapshot.estimate_version is None
            or snapshot.estimate_version.estimate is None
            or snapshot.estimate_version.estimate.organization_id != org_id):
        abort(404)
    return render_template("pricing_engine/snapshot_detail.html", snapshot=snapshot, rules=policy_rules(snapshot))
