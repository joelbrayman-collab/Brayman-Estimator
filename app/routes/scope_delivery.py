"""Project Hub PRICE — Scope Delivery Review (FG-031 Slice A)."""

from app.services.local_time import local_today
from app import db
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.models import Project
from app.models.estimate import Estimate, EstimateLineItem, EstimateVersion
from app.services.auth import form_actor
from app.services.estimate_scope_delivery import (
    EstimateScopeDeliveryError,
    approve_all_scope_routing,
    assemble_scope_delivery_review,
    confirm_scope_delivery,
    save_scope_delivery,
)
from app.services.organizations import get_current_organization_id
from app.services.subcontract_quote import (
    SubcontractQuoteError,
    receive_quote,
    reject_quote,
    select_quote,
)

scope_delivery_bp = Blueprint("scope_delivery", __name__, url_prefix="/projects")


def _project(project_id: int):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=project_id, organization_id=org_id).first_or_404()
    return project, org_id


def _actor_user_id():
    if getattr(current_user, "is_authenticated", False):
        return getattr(current_user, "id", None)
    return None


def _selected_version(project, org_id):
    version_id = request.args.get("version_id", type=int) or request.form.get(
        "version_id", type=int
    )
    estimate_id = request.args.get("estimate_id", type=int) or request.form.get(
        "estimate_id", type=int
    )
    version = None
    if version_id:
        version = EstimateVersion.query.get(version_id)
        if version is None:
            return None
        estimate = version.estimate
        if estimate is None or estimate.project_id != project.id:
            return None
        if project.organization_id != org_id:
            return None
        return version
    if estimate_id:
        estimate = Estimate.query.filter_by(
            id=estimate_id, project_id=project.id
        ).first()
        if estimate is not None:
            return estimate.current_version
    return None


def _review_redirect(project, version=None):
    from app.services.return_path import from_request

    back = from_request()  # opened from a Guided Estimating stage: go back there
    if back:
        return redirect(back)
    kwargs = {"project_id": project.id}
    if version is not None:
        kwargs["version_id"] = version.id
        if version.estimate_id:
            kwargs["estimate_id"] = version.estimate_id
    return redirect(url_for("scope_delivery.review", **kwargs))


@scope_delivery_bp.route("/<int:project_id>/scope-delivery")
def review(project_id):
    project, org_id = _project(project_id)
    version = _selected_version(project, org_id)
    review_model = assemble_scope_delivery_review(
        project=project,
        version=version,
        organization_id=org_id,
        actor=form_actor("actor_display_name", fallback="office-reviewer"),
    )
    from app.services.suggested_cost import labour_suggestion, material_suggestion

    for row in review_model["rows"]:
        row["labour_suggestion"] = labour_suggestion(row["line_item"])
        row["material_suggestion"] = material_suggestion(row["line_item"])
    return render_template(
        "projects/scope_delivery.html",
        project=project,
        review=review_model,
    )


def _suggestion_action(project_id, line_id, which, done):
    from app.services import suggested_cost as sc

    project, org_id = _project(project_id)
    line = EstimateLineItem.query.get_or_404(line_id)
    version = _selected_version(project, org_id)
    if version is None:
        flash("Open the estimate version first.", "error")
        return _review_redirect(project)
    action = getattr(sc, which)
    try:
        options = {}
        if which == "apply_labour_suggestion":
            options = dict(includes_profit=request.form.get("includes_profit") == "yes",
                           payable=request.form.get("payable", ""), quote_id=request.form.get("quote_id"))
        action(line_id, actor=form_actor("actor_display_name"), version=version, **options)
        flash(done, "success")
    except (sc.SuggestedCostError, SubcontractQuoteError) as exc:
        db.session.rollback()
        flash(str(exc), "error")
    return _review_redirect(project, version)


@scope_delivery_bp.route("/<int:project_id>/scope-delivery/lines/<int:line_id>/suggested-cost/apply", methods=["POST"])
def apply_suggested_cost(project_id, line_id):
    which = "apply_material_suggestion" if request.form.get("kind") == "material" else "apply_labour_suggestion"
    return _suggestion_action(project_id, line_id, which, "Suggested cost confirmed on the line. Costing needs re-approval before pricing.")


@scope_delivery_bp.route("/<int:project_id>/scope-delivery/lines/<int:line_id>/suggested-cost/revert", methods=["POST"])
def revert_suggested_cost(project_id, line_id):
    return _suggestion_action(project_id, line_id, "revert_labour_suggestion", "Quote cost removed. The line is back to its earlier cost.")


@scope_delivery_bp.route(
    "/<int:project_id>/scope-delivery/lines/<int:line_id>/save",
    methods=["POST"],
)
def save_row(project_id, line_id):
    project, org_id = _project(project_id)
    line = EstimateLineItem.query.get_or_404(line_id)
    actor = form_actor("actor_display_name")
    try:
        row = save_scope_delivery(
            line,
            material_procurement=request.form.get("material_procurement") or "",
            labour_delivery=request.form.get("labour_delivery") or "",
            actor=actor,
            organization_id=org_id,
            project_id=project.id,
            user_id=_actor_user_id(),
        )
        version = row.estimate_version
        flash("Scope delivery saved. Confirmation is still required.", "success")
        return _review_redirect(project, version)
    except EstimateScopeDeliveryError as exc:
        flash(str(exc), "error")
        return _review_redirect(project, _selected_version(project, org_id))


@scope_delivery_bp.route(
    "/<int:project_id>/scope-delivery/lines/<int:line_id>/confirm",
    methods=["POST"],
)
def confirm_row(project_id, line_id):
    project, org_id = _project(project_id)
    line = EstimateLineItem.query.get_or_404(line_id)
    actor = form_actor("actor_display_name")
    try:
        row = confirm_scope_delivery(
            line,
            actor=actor,
            organization_id=org_id,
            project_id=project.id,
            user_id=_actor_user_id(),
        )
        flash("Scope delivery confirmed for this line.", "success")
        return _review_redirect(project, row.estimate_version)
    except EstimateScopeDeliveryError as exc:
        flash(str(exc), "error")
        return _review_redirect(project, _selected_version(project, org_id))


@scope_delivery_bp.route(
    "/<int:project_id>/scope-delivery/approve-all",
    methods=["POST"],
)
def approve_all(project_id):
    project, org_id = _project(project_id)
    version = _selected_version(project, org_id)
    if version is None:
        review_model = assemble_scope_delivery_review(
            project=project,
            organization_id=org_id,
            actor=form_actor("actor_display_name", fallback="office-reviewer"),
        )
        version = review_model["version"]
    if version is None:
        flash("No estimate version is available for scope routing.", "error")
        return redirect(url_for("scope_delivery.review", project_id=project.id))
    actor = form_actor("actor_display_name")
    try:
        result = approve_all_scope_routing(
            version,
            actor=actor,
            organization_id=org_id,
            project_id=project.id,
            user_id=_actor_user_id(),
        )
        count = len(result["confirmed"])
        skipped = len(result["skipped"])
        flash(
            f"Approved scope routing for {count} eligible line"
            f"{'' if count == 1 else 's'}. "
            f"{skipped} line{'' if skipped == 1 else 's'} skipped.",
            "success",
        )
    except EstimateScopeDeliveryError as exc:
        flash(str(exc), "error")
    return _review_redirect(project, version)


@scope_delivery_bp.route("/<int:project_id>/scope-delivery/labour-quote-request")
def labour_quote_request(project_id):
    """Printable sheet of the lines a subcontractor does, to send out for a labour quote.

    Quantities are the estimate's own. Quote and allowance stay blank; nothing is priced
    here and the returned quote is recorded as evidence on the Scope Delivery Review.
    """
    from datetime import date

    project, org_id = _project(project_id)
    version = _selected_version(project, org_id)
    review_model = assemble_scope_delivery_review(
        project=project, version=version, organization_id=org_id,
        actor=form_actor("actor_display_name", fallback="office-reviewer"),
    )
    rows = [
        {
            "section": row["section"].name if getattr(row["section"], "name", None) else "",
            "description": row["line_item"].description,
            "qty": row["line_item"].quantity,
            "unit": row["line_item"].unit,
            "labour": row["labour_delivery"],
        }
        for row in review_model["rows"]
        if row["quote_review"] and row["quote_review"]["eligible"]
    ]
    return render_template(
        "projects/labour_quote_request.html",
        project=project, review=review_model, rows=rows, issued_on=local_today().isoformat(),
    )


@scope_delivery_bp.route(
    "/<int:project_id>/scope-delivery/lines/<int:line_id>/quotes/receive",
    methods=["POST"],
)
def receive_quote_row(project_id, line_id):
    project, org_id = _project(project_id)
    line = EstimateLineItem.query.get_or_404(line_id)
    actor = form_actor("actor_display_name")
    try:
        receive_quote(
            line,
            actor=actor,
            organization_id=org_id,
            project_id=project.id,
            subcontractor_id=request.form.get("subcontractor_id", type=int),
            subcontractor_code=request.form.get("subcontractor_code"),
            subcontractor_legal_name=request.form.get("subcontractor_legal_name"),
            quote_reference=request.form.get("quote_reference") or "",
            amount=request.form.get("amount") or "",
            currency=request.form.get("currency") or "CAD",
            quote_date=request.form.get("quote_date") or "",
            expires_on=request.form.get("expires_on") or None,
            included_scope=request.form.get("included_scope"),
            exclusions=request.form.get("exclusions"),
            provenance_note=request.form.get("provenance_note"),
            user_id=_actor_user_id(),
        )
        flash("Subcontract quote recorded. It is evidence only and does not set cost.", "success")
        return _review_redirect(project, _selected_version(project, org_id))
    except SubcontractQuoteError as exc:
        flash(str(exc), "error")
        return _review_redirect(project, _selected_version(project, org_id))


@scope_delivery_bp.route(
    "/<int:project_id>/scope-delivery/quotes/<int:quote_id>/select",
    methods=["POST"],
)
def select_quote_row(project_id, quote_id):
    project, org_id = _project(project_id)
    actor = form_actor("actor_display_name")
    try:
        row = select_quote(
            quote_id,
            actor=actor,
            organization_id=org_id,
            project_id=project.id,
            user_id=_actor_user_id(),
        )
        flash("Quote selected as evidence. Working cost was not changed.", "success")
        version = row.estimate_version
        return _review_redirect(project, version)
    except SubcontractQuoteError as exc:
        flash(str(exc), "error")
        return _review_redirect(project, _selected_version(project, org_id))


@scope_delivery_bp.route(
    "/<int:project_id>/scope-delivery/quotes/<int:quote_id>/reject",
    methods=["POST"],
)
def reject_quote_row(project_id, quote_id):
    project, org_id = _project(project_id)
    actor = form_actor("actor_display_name")
    try:
        row = reject_quote(
            quote_id,
            actor=actor,
            organization_id=org_id,
            project_id=project.id,
            user_id=_actor_user_id(),
        )
        flash("Quote marked rejected. Historical evidence was kept.", "success")
        return _review_redirect(project, row.estimate_version)
    except SubcontractQuoteError as exc:
        flash(str(exc), "error")
        return _review_redirect(project, _selected_version(project, org_id))
