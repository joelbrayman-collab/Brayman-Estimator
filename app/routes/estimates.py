from decimal import Decimal

from io import BytesIO

from flask_login import current_user
from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from app import db
from app.models import (
    Assembly,
    CostItem,
    Estimate,
    EstimateLineItem,
    EstimateSection,
    EstimateVersion,
    Project,
)
from app.services.estimate_approval import has_accepted_proposal, is_approved
from app.models.estimate import ESTIMATE_STATUSES, ESTIMATE_VERSION_STATUSES
from app.services import (
    EstimateServiceError,
    clone_current_version,
    create_estimate,
    lock_version,
    set_current_version,
    suggest_next_estimate_number,
    toggle_estimate_archive,
    unlock_version,
    update_estimate_version,
)
from app.services.estimate_builder import (
    add_assembly_line,
    add_cost_item_line,
    add_manual_line,
    create_section,
    delete_line_item,
    delete_section,
    reorder_line_item,
    reorder_section,
    update_line_item,
    update_section,
    update_version_pricing,
)
from app.services.estimate_output import (
    assemble_internal_cost_breakdown,
    named_method_governs,
)
from app.services.auth import signed_in_approver
from app.services.estimate_costing import (
    EstimateCostingError,
    approve_all_costing,
    costing_review_context,
)
from app.services.organizations import get_current_organization_id

estimates_bp = Blueprint("estimates", __name__, url_prefix="/estimates")

ESTIMATE_PROJECT_MISMATCH = "That project is not the project for this estimate."


def _get_scoped_estimate_or_404(id):
    org_id = get_current_organization_id()
    return (
        Estimate.query.join(Project)
        .filter(Estimate.id == id, Estimate.organization_id == org_id, Project.organization_id == org_id)
        .first_or_404()
    )


def _projects():
    org_id = get_current_organization_id()
    from app.services.time_entry import customer_projects_only  # Shop / Company Work has no estimate

    return customer_projects_only(Project.query.filter_by(organization_id=org_id)).order_by(Project.name.asc()).all()


def _active_cost_items():
    org_id = get_current_organization_id()
    return CostItem.query.filter_by(organization_id=org_id, is_active=True).order_by(CostItem.code.asc()).all()


def _active_assemblies():
    org_id = get_current_organization_id()
    return Assembly.query.filter_by(organization_id=org_id, is_active=True).order_by(Assembly.code.asc()).all()


def _get_estimate_version(estimate_id, version_id):
    estimate = _get_scoped_estimate_or_404(estimate_id)
    version = EstimateVersion.query.filter_by(
        id=version_id,
        estimate_id=estimate.id,
    ).first()
    if version is None:
        abort(404)
    return estimate, version


def _get_section(estimate_id, version_id, section_id):
    estimate, version = _get_estimate_version(estimate_id, version_id)
    section = EstimateSection.query.filter_by(
        id=section_id,
        estimate_version_id=version.id,
    ).first()
    if section is None:
        abort(404)
    return estimate, version, section


def _get_line_item(estimate_id, version_id, section_id, item_id):
    estimate, version, section = _get_section(estimate_id, version_id, section_id)
    item = EstimateLineItem.query.filter_by(
        id=item_id,
        estimate_section_id=section.id,
    ).first()
    if item is None:
        abort(404)
    return estimate, version, section, item


def _accepted_version_ids(estimate):
    from app.models.proposal import Proposal

    return {row[0] for row in db.session.query(Proposal.estimate_version_id)
            .join(EstimateVersion, Proposal.estimate_version_id == EstimateVersion.id)
            .filter(EstimateVersion.estimate_id == estimate.id,
                    Proposal.organization_id == estimate.organization_id, Proposal.status == "Accepted")}


def _version_proposals(version):
    from app.models.proposal import Proposal

    return Proposal.query.filter_by(estimate_version_id=version.id).order_by(Proposal.id.desc()).all()


def _sign_off_blockers(version):
    from app.services.proposal_acceptance import estimate_sign_off_blockers

    return estimate_sign_off_blockers(version)


def _builder_context(estimate, version, **extra):
    from app.models.organization import Organization
    from app.models.pricing_engine import EstimatePricingSnapshot, OrganizationPricingPolicy

    snapshot = EstimatePricingSnapshot.query.filter_by(
        estimate_version_id=version.id,
        organization_id=estimate.project.organization_id,
    ).first()
    org_id = get_current_organization_id()
    approved_policies = []
    if Organization.query.get(org_id) is not None:
        approved_policies = (
            OrganizationPricingPolicy.query.filter_by(
                organization_id=org_id,
                approval_status="ORG_APPROVED",
            )
            .order_by(OrganizationPricingPolicy.policy_code.asc())
            .all()
        )
    context = {
        "estimate": estimate,
        "version": version,
        "cost_items": _active_cost_items(),
        "assemblies": _active_assemblies(),
        "editable": not version.is_locked,
        "pricing_snapshot": snapshot,
        "named_method_governs": named_method_governs(snapshot),
        "version_named_method_governs": named_method_governs,  # presentation: Version History tab totals
        "approved_pricing_policies": approved_policies,
        "costing_review": costing_review_context(version),
        "version_proposals": _version_proposals(version),
        "sign_off_blockers": _sign_off_blockers(version),
        "approval_email": _approval_email_context(version),
        "project_economics": _project_economics(version),
        "pricing_gap": _pricing_gap(version),
    }
    context.update(extra)
    return context


def _approval_email_context(version):
    """The "Email <owner> for approval" button on the estimate (22 Dec 2026): who it goes to and whether it may be sent."""
    from flask_login import current_user

    from app.services import estimate_review_flow as ERF

    try:
        user = current_user._get_current_object()
        can, why = ERF.can_send(version, user)
        candidates, default = ERF.reviewer_options(version, user)
        pending = ERF.pending_request(version)
        changed = ERF.changed_after_sent(version)
        ended = ERF.outcome(version)
    except Exception:  # noqa: BLE001 - the page still opens without the button
        return {"can": False, "why": "", "pending": None, "candidates": [], "default": None, "changed": False,
                "ended": None, "withdraw": None}
    ended = ended if ended and ended["state"] in ("declined", "voided", "expired") else None
    return {"can": bool(can and candidates), "why": why, "pending": pending, "candidates": candidates,
            "default": default, "changed": changed, "ended": ended, "withdraw": ERF.withdraw_request_id(pending, user)}


def _project_economics(version):
    from app.services.estimate_economics import economics

    return economics(version)


def _pricing_gap(version):
    from app.services.estimate_economics import preview_gap

    try:
        return preview_gap(version)
    except Exception:  # noqa: BLE001 - an explanation never blocks the page
        return None


def _render_builder(estimate, version, **extra):
    accepted_ids = _accepted_version_ids(estimate)
    accepted = version.id in accepted_ids
    if accepted:
        extra["editable"] = False
    return render_template(
        "estimates/version_detail.html",
        customer_issue=_customer_issue(estimate),
        accepted=accepted, accepted_ids=accepted_ids,
        **_builder_context(estimate, version, **extra),
    )


def _customer_issue(estimate):
    """Ben's approval of the customer estimate for issue (3 Nov 2026); None when there is nothing to show."""
    from app.services.internal_approval import (
        customer_estimate_revisions,
        customer_issue_status_for_estimate,
        file_missing_signed_copies,
    )

    file_missing_signed_copies(customer_estimate_revisions(estimate))  # review SF2
    return customer_issue_status_for_estimate(estimate)


def _estimate_form_values(estimate=None, suggested_number=None):
    if request.method == "POST":
        return {
            "project_id": request.form.get("project_id", "").strip(),
            "estimate_number": request.form.get("estimate_number", "").strip(),
            "title": request.form.get("title", "").strip(),
            "status": request.form.get("status", "Draft").strip(),
        }

    if estimate is None:
        return {
            "project_id": "",
            "estimate_number": suggested_number
            or suggest_next_estimate_number(
                organization_id=get_current_organization_id()
            ),
            "title": "",
            "status": "Draft",
        }

    return {
        "project_id": str(estimate.project_id),
        "estimate_number": estimate.estimate_number,
        "title": estimate.title,
        "status": estimate.status,
    }


def _version_clone_form_values():
    if request.method == "POST":
        return {
            "version_label": request.form.get("version_label", "").strip(),
            "revision_reason": request.form.get("revision_reason", "").strip(),
        }

    return {
        "version_label": "",
        "revision_reason": "",
    }


def _version_edit_form_values(version=None):
    if request.method == "POST":
        return {
            "version_label": request.form.get("version_label", "").strip(),
            "revision_reason": request.form.get("revision_reason", "").strip(),
            "status": request.form.get("version_status", "Draft").strip(),
            "overhead_percent": request.form.get("overhead_percent", "0").strip(),
            "profit_percent": request.form.get("profit_percent", "0").strip(),
            "tax_percent": request.form.get("tax_percent", "0").strip(),
        }

    if version is None:
        return {
            "version_label": "",
            "revision_reason": "",
            "status": "Draft",
            "overhead_percent": "0.00",
            "profit_percent": "0.00",
            "tax_percent": "0.00",
        }

    return {
        "version_label": version.version_label or "",
        "revision_reason": version.revision_reason or "",
        "status": version.status,
        "overhead_percent": f"{version.overhead_percent:.2f}",
        "profit_percent": f"{version.profit_percent:.2f}",
        "tax_percent": f"{version.tax_percent:.2f}",
    }


def _estimate_percentage(value, label):
    from app.services.money_input import parse_decimal
    from app.services.service_work_orders import ServiceError

    try:
        return parse_decimal(value or "0", label, maximum=Decimal("999999.99"), allow_zero=True), None
    except ServiceError:
        return None, f"{label} must be between 0 and 999,999.99 with up to two decimal places. Nothing was saved."


@estimates_bp.route("/")
def list_estimates():
    org_id = get_current_organization_id()
    estimates = (
        Estimate.query.join(Project)
        .filter(Estimate.organization_id == org_id, Project.organization_id == org_id)
        .order_by(Estimate.updated_at.desc())
        .all()
    )
    return render_template("estimates/list.html", estimates=estimates)


@estimates_bp.route("/new", methods=["GET", "POST"])
def create_estimate_route():
    projects = _projects()
    operating_project_id = request.args.get("project_id", type=int)
    next_view = (request.args.get("next") or request.form.get("next") or "").strip()
    bound_project = None
    if operating_project_id:
        bound_project = next((row for row in projects if row.id == operating_project_id), None)
    lock_project = bound_project is not None
    form = _estimate_form_values()
    if bound_project is not None and request.method != "POST":
        form["project_id"] = str(bound_project.id)

    if not projects:
        return render_template(
            "estimates/form.html",
            form=form,
            projects=projects,
            estimate=None,
            statuses=ESTIMATE_STATUSES,
            lock_project=False,
            operating_project_id=None,
            next_view="",
            cancel_url=url_for("estimates.list_estimates"),
        )

    if request.method == "POST":
        project_id = request.form.get("project_id", type=int)
        try:
            if operating_project_id:
                if bound_project is None:
                    raise EstimateServiceError("Project not found.")
                if project_id != bound_project.id:
                    raise EstimateServiceError(ESTIMATE_PROJECT_MISMATCH)
                project_id = bound_project.id
            estimate = create_estimate(
                project_id=project_id,
                estimate_number=form["estimate_number"],
                title=form["title"],
                status=form["status"] or "Draft",
            )
        except EstimateServiceError as exc:
            flash(str(exc), "error")
            return render_template(
                "estimates/form.html",
                form=form,
                projects=projects,
                estimate=None,
                statuses=ESTIMATE_STATUSES,
                lock_project=lock_project,
                operating_project_id=operating_project_id if bound_project else None,
                next_view=next_view,
                cancel_url=(
                    url_for("projects.view_project", id=bound_project.id)
                    if next_view == "hub" and bound_project
                    else url_for("estimates.list_estimates")
                ),
            )

        flash("Estimate created with Version 1.", "success")
        return redirect(url_for("estimates.view_estimate", id=estimate.id))

    return render_template(
        "estimates/form.html",
        form=form,
        projects=projects,
        estimate=None,
        statuses=ESTIMATE_STATUSES,
        lock_project=lock_project,
        operating_project_id=operating_project_id if bound_project else None,
        next_view=next_view,
        cancel_url=(
            url_for("projects.view_project", id=bound_project.id)
            if next_view == "hub" and bound_project
            else url_for("estimates.list_estimates")
        ),
    )


@estimates_bp.route("/<int:id>")
def view_estimate(id):
    estimate = _get_scoped_estimate_or_404(id)
    current = estimate.current_version
    accepted_ids = _accepted_version_ids(estimate)
    current_snapshot = current.pricing_snapshot if current is not None else None
    return render_template(
        "estimates/detail.html",
        estimate=estimate,
        clone_form=_version_clone_form_values(),
        approved=is_approved(current), accepted=bool(current and current.id in accepted_ids), accepted_ids=accepted_ids,
        named_method_governs=named_method_governs,
        current_named_method_governs=named_method_governs(current_snapshot),
        current_pricing_snapshot=current_snapshot,
        work_panel=_work_panel(estimate),
        customer_issue=_customer_issue(estimate),
    )


def _work_panel(estimate):
    """The selected work this estimate is for, with Add work (28 Oct 2026). Read only; never fails the page."""
    try:
        from app.services.selected_work import estimate_panel

        return estimate_panel(estimate)
    except Exception:  # noqa: BLE001 - the panel is an addition to the page
        return None


@estimates_bp.route("/<int:id>/edit", methods=["GET", "POST"])
def edit_estimate(id):
    estimate = _get_scoped_estimate_or_404(id)
    projects = _projects()
    form = _estimate_form_values(estimate)
    version = estimate.current_version
    version_form = _version_edit_form_values(version)
    approved = is_approved(version)
    accepted_ids = _accepted_version_ids(estimate)
    accepted = bool(version and version.id in accepted_ids)
    project_fixed = bool(accepted_ids) or approved or any(is_approved(v) for v in estimate.versions if v.id != estimate.current_version_id)
    if project_fixed:
        form["project_id"] = str(estimate.project_id)

    if request.method == "POST":
        errors = []
        if not form["estimate_number"]:
            errors.append("Estimate number is required.")
        if not form["title"]:
            errors.append("Estimate title is required.")

        project_id = request.form.get("project_id", type=int)
        if not project_id:
            errors.append("Project is required.")
        elif not any(row.id == project_id for row in projects) or (project_fixed and project_id != estimate.project_id):
            errors.append("Choose an available project from this company.")

        duplicate = Estimate.query.filter(
            Estimate.organization_id == estimate.organization_id,
            Estimate.estimate_number == form["estimate_number"],
            Estimate.id != estimate.id,
        ).first()
        if duplicate:
            errors.append(
                f'An estimate with number "{form["estimate_number"]}" already exists.'
            )

        if form["status"] and form["status"] not in ESTIMATE_STATUSES:
            errors.append("Select a valid estimate status.")

        parsed = {}
        if accepted and any(key in request.form for key in (
            "overhead_percent", "profit_percent", "tax_percent", "version_status", "version_label", "revision_reason"
        )):
            errors.append("Changes were not saved. The proposal was accepted. Use a change order to change the price.")
        if version is not None and not (accepted or version.is_locked):
            for field, label in (
                ("overhead_percent", "Overhead percent"),
                ("profit_percent", "Profit percent"),
                ("tax_percent", "Tax percent"),
            ):
                value, error = _estimate_percentage(version_form[field], label)
                if error:
                    errors.append(error)
                else:
                    parsed[field] = value

            if (
                version_form["status"]
                and version_form["status"] not in ESTIMATE_VERSION_STATUSES
            ):
                errors.append("Select a valid version status.")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template(
                "estimates/form.html",
                form=form,
                version_form=version_form, approved=approved, accepted=accepted, lock_project=project_fixed,
                projects=projects,
                estimate=estimate,
                statuses=ESTIMATE_STATUSES,
                version_statuses=ESTIMATE_VERSION_STATUSES,
            )

        estimate.project_id = project_id
        estimate.estimate_number = form["estimate_number"]
        estimate.title = form["title"]
        estimate.status = form["status"] or "Draft"

        if version is not None and (accepted or version.is_locked):
            db.session.commit()
            flash(
                "Estimate updated. Current version is locked, so version values were not changed.",
                "success",
            )
            return redirect(url_for("estimates.view_estimate", id=estimate.id))

        if version is not None:
            try:
                update_estimate_version(
                    version,
                    version_label=version_form["version_label"],
                    revision_reason=version_form["revision_reason"],
                    status=version_form["status"],
                    overhead_percent=parsed["overhead_percent"],
                    profit_percent=parsed["profit_percent"],
                    tax_percent=parsed["tax_percent"],
                )
            except EstimateServiceError as exc:
                db.session.rollback()
                flash(str(exc), "error")
                return render_template(
                    "estimates/form.html",
                    form=form,
                    version_form=version_form, approved=approved, accepted=accepted, lock_project=project_fixed,
                    projects=projects,
                    estimate=estimate,
                    statuses=ESTIMATE_STATUSES,
                    version_statuses=ESTIMATE_VERSION_STATUSES,
                )
        else:
            db.session.commit()

        flash("Estimate updated successfully.", "success")
        return redirect(url_for("estimates.view_estimate", id=estimate.id))

    return render_template(
        "estimates/form.html",
        form=form,
        version_form=version_form, approved=approved, accepted=accepted, lock_project=project_fixed,
        projects=projects,
        estimate=estimate,
        statuses=ESTIMATE_STATUSES,
        version_statuses=ESTIMATE_VERSION_STATUSES,
    )


@estimates_bp.route("/<int:id>/toggle-archive", methods=["POST"])
def toggle_archive(id):
    estimate = _get_scoped_estimate_or_404(id)
    toggle_estimate_archive(estimate)
    state = "archived" if estimate.status == "Archived" else "restored from archive"
    flash(f'Estimate "{estimate.estimate_number}" {state}.', "success")
    return redirect(url_for("estimates.list_estimates"))


@estimates_bp.route("/<int:id>/versions/new", methods=["POST"])
def create_version(id):
    estimate = _get_scoped_estimate_or_404(id)
    if has_accepted_proposal(estimate.current_version):
        flash("The customer accepted this proposal. Use a change order for changes.", "error")
        return redirect(url_for("estimates.view_estimate", id=id, _anchor="new-version"))
    if is_approved(estimate.current_version):
        flash("This version is approved. Use the revision form to explain the change.", "error")
        return redirect(url_for("estimates.view_estimate", id=id, _anchor="new-version"))
    form = _version_clone_form_values()

    try:
        version = clone_current_version(
            estimate,
            version_label=form["version_label"],
            revision_reason=form["revision_reason"],
        )
    except EstimateServiceError as exc:
        flash(str(exc), "error")
        current = estimate.current_version
        accepted_ids = _accepted_version_ids(estimate)
        current_snapshot = current.pricing_snapshot if current is not None else None
        return render_template(
            "estimates/detail.html",
            estimate=estimate,
            clone_form=form, accepted_ids=accepted_ids,
            named_method_governs=named_method_governs,
            current_named_method_governs=named_method_governs(current_snapshot),
            current_pricing_snapshot=current_snapshot,
        )

    flash(f"Created {version.display_label} and set it as current.", "success")
    return redirect(url_for("estimates.view_estimate", id=estimate.id))


@estimates_bp.route("/<int:id>/versions/<int:version_id>/review-detail")
def review_detail(id, version_id):
    from app.models.subcontractor import SubcontractQuoteEvidence
    from app.services.financial_access import can_issue_customer_estimate
    from app.services.work_packages import participating_lines

    estimate, version = _get_estimate_version(id, version_id)
    org = get_current_organization_id()
    if not can_issue_customer_estimate(current_user, org):
        abort(403)
    quotes = SubcontractQuoteEvidence.query.filter_by(
        organization_id=org, project_id=estimate.project_id, estimate_id=id,
        estimate_version_id=version_id, selection_status="SELECTED",
    ).all()
    from app.services.estimate_economics import preview_gap
    lines = participating_lines(version)
    saved = sum((line.sell_price or Decimal(0) for line in lines), Decimal(0))
    figures = _project_economics(version)
    return render_template(
        "estimates/review_detail.html", estimate=estimate, version=version,
        quotes={q.estimate_line_item_id: q for q in quotes},
        included={line.id for line in lines}, figures=figures, saved_total=saved,
        pricing_gap=preview_gap(version, figures, saved_line_total=saved),
    )


@estimates_bp.route("/<int:id>/versions/<int:version_id>/internal-breakdown")
def internal_cost_breakdown(id, version_id):
    estimate, version = _get_estimate_version(id, version_id)
    view = assemble_internal_cost_breakdown(estimate, version)
    view["project_economics"] = _project_economics(version)
    return render_template("estimates/internal_breakdown.html", **view)


@estimates_bp.route("/<int:id>/versions/<int:version_id>/contractor-package.pdf")
def contractor_estimate_package(id, version_id):
    """The governed Contractor Estimate Package (landscape; internal, 30 Oct 2026)."""
    from flask import Response

    from app.services.auth import current_actor_display_name
    from app.services.contractor_estimate_package import build_contractor_estimate_package

    estimate, version = _get_estimate_version(id, version_id)
    pdf = build_contractor_estimate_package(version, generated_by=current_actor_display_name(fallback=""))
    name = f"{estimate.estimate_number}_{version.version_number}_CONTRACTOR_ESTIMATE_PACKAGE.pdf".replace(" ", "_")
    return Response(pdf, mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "no-store"})


@estimates_bp.route("/<int:id>/versions/<int:version_id>/print.pdf")
def print_version(id, version_id):
    from app.services.desk_print import render_fact_sheet

    estimate, version = _get_estimate_version(id, version_id)
    lines = []
    for section in version.sections:
        for item in section.line_items:
            lines.append(f"{item.description} — {item.quantity} {item.unit}")
    payload = render_fact_sheet(
        version.display_label,
        [
            (
                "Estimate",
                [
                    estimate.estimate_number,
                    estimate.project.name,
                    estimate.project.client.name,
                ],
            ),
            ("Lines", lines),
        ],
    )
    from app.models.construction_drawing import ATTACH_ESTIMATE_VERSION
    from app.services.construction_drawings import append_drawings, current_attachment

    payload = append_drawings(payload, current_attachment(ATTACH_ESTIMATE_VERSION, version.id))
    return send_file(
        BytesIO(payload),
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"estimate-{estimate.id}-v{version.id}.pdf",
    )


@estimates_bp.route("/<int:id>/versions/<int:version_id>")
def view_version(id, version_id):
    estimate, version = _get_estimate_version(id, version_id)
    editing_item_id = request.args.get("edit_item", type=int)
    item_edit_form = None

    if editing_item_id is not None:
        item = EstimateLineItem.query.get(editing_item_id)
        if (
            item is not None
            and item.section.estimate_version_id == version.id
        ):
            item_edit_form = {
                "code": item.code or "",
                "description": item.description,
                "quantity": f"{item.quantity}",
                "unit": item.unit,
                "unit_cost": f"{item.unit_cost}",
                "waste_percent": f"{item.waste_percent:.2f}",
                "markup_percent": f"{item.markup_percent:.2f}",
                "notes": item.notes or "",
                "costing_override_reason": item.costing_override_reason or "",
            }
        else:
            editing_item_id = None

    return _render_builder(
        estimate,
        version,
        editing_item_id=editing_item_id,
        item_edit_form=item_edit_form,
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/set-current",
    methods=["POST"],
)
def set_current(id, version_id):
    estimate, version = _get_estimate_version(id, version_id)

    try:
        set_current_version(estimate, version)
    except EstimateServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("estimates.view_estimate", id=estimate.id))

    flash(f"{version.display_label} is now the current version.", "success")
    return redirect(url_for("estimates.view_estimate", id=estimate.id))


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/lock",
    methods=["POST"],
)
def lock_estimate_version(id, version_id):
    estimate, version = _get_estimate_version(id, version_id)
    lock_version(version)
    flash(f"{version.display_label} locked.", "success")
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/unlock",
    methods=["POST"],
)
def unlock_estimate_version(id, version_id):
    from app.services.estimate_approval import EstimateApprovalError

    estimate, version = _get_estimate_version(id, version_id)
    try:
        unlock_version(version)
    except EstimateApprovalError as exc:
        flash(str(exc), "error")
    else:
        flash(f"{version.display_label} unlocked.", "success")
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/revise",
    methods=["POST"],
)
def revise_approved_version(id, version_id):
    """Change an approved estimate: a successor version (Gate 1 is immutable, 30 Oct 2026)."""
    from app.services.auth import form_actor
    from app.services.estimate_approval import EstimateApprovalError, create_successor_version

    estimate, version = _get_estimate_version(id, version_id)
    try:
        successor = create_successor_version(version, actor=form_actor("actor", fallback=""),
                                             reason=request.form.get("reason", ""))
    except EstimateApprovalError as exc:
        flash(str(exc), "error")
        return redirect(url_for("estimates.view_version", id=estimate.id, version_id=version.id))
    flash(f"{successor.display_label} started from approved {version.display_label}. The approval stays on record; "
          "approve the new version when it is ready.", "success")
    return redirect(url_for("estimates.view_version", id=estimate.id, version_id=successor.id))


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/pricing",
    methods=["POST"],
)
def update_pricing(id, version_id):
    estimate, version = _get_estimate_version(id, version_id)
    form = {
        "overhead_percent": request.form.get("overhead_percent", "0").strip(),
        "profit_percent": request.form.get("profit_percent", "0").strip(),
        "tax_percent": request.form.get("tax_percent", "0").strip(),
    }

    try:
        update_version_pricing(
            version,
            overhead_percent=form["overhead_percent"],
            profit_percent=form["profit_percent"],
            tax_percent=form["tax_percent"],
        )
    except EstimateServiceError as exc:
        flash(str(exc), "error")
        return _render_builder(estimate, version, pricing_form=form)

    flash("Pricing percentages updated.", "success")
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/project-pricing",
    methods=["POST"],
)
def update_project_pricing(id, version_id):
    """Project pricing: the estimate's labour rate and target gross margin (Joel, 30 Oct 2026)."""
    from app.services.estimate_economics import EstimateEconomicsError, set_project_pricing
    from app.services.return_path import from_request

    estimate, version = _get_estimate_version(id, version_id)
    # Always return to the Project pricing panel: a message shown at the top of a long page was never seen,
    # so a refused save (e.g. a rate that differs from the company default with no reason) looked like a silent revert.
    back = (from_request() or url_for("estimates.view_version", id=estimate.id, version_id=version.id)) + "#project-pricing"
    from app.services.company_claim import claim_company
    from app.services.estimate_economics import project_values

    claim_company(estimate.project.organization_id)
    if request.form.get("seen_pricing") != project_values(version)["pricing_form_state"]:
        db.session.rollback()
        flash("Project pricing changed since this page opened. Nothing was saved. Review the current figures before trying again.", "error")
        return redirect(back)
    try:
        done = set_project_pricing(
            version,
            actor=signed_in_approver(),
            labour_rate=request.form.get("labour_rate", "").strip(),
            margin_percent=request.form.get("margin_percent", "").strip(),
            reason=request.form.get("reason", ""),
            organization_id=estimate.project.organization_id,
            user_id=getattr(current_user, "id", None),
        )
        # Both parts of this single form must succeed before saving either.
        if request.form.get("winter_form") == "1":
            from app.services.winter_job import WinterJobError, set_winter_settings

            try:
                winter = set_winter_settings(
                    version, actor=signed_in_approver(), winter_job=request.form.get("winter_job") == "1",
                    increase_percent=request.form.get("winter_time_increase_percent", "").strip(),
                    propane_per_crew_day=request.form.get("propane_per_crew_day", "").strip(),
                    user_id=getattr(current_user, "id", None), commit=False)
            except WinterJobError as exc:
                raise EstimateEconomicsError(str(exc)) from exc
            if winter["changed"]:
                done = dict(done, changed=True)
                flash("Winter settings saved: " + (
                    f"winter job on, {winter['adjusted_labour_hours']} labour hours, {winter['crew_days']} crew days, "
                    f"propane ${winter['winter_heat_cost']}." if winter["winter_job"] else "winter job off."), "success")
        db.session.commit()
    except EstimateEconomicsError as exc:
        db.session.rollback()
        # Keep edits only in this response. Never carry unsaved inputs to another
        # project, user or tab, or grant a stale form a fresh pricing state.
        if (version.status != "Draft" or version.is_locked or version.id in _accepted_version_ids(estimate)
                or request.form.get("seen_pricing") != project_values(version)["pricing_form_state"]):
            flash("Pricing is no longer editable as opened. Review the current estimate.", "error")
            return redirect(back)
        return render_template("estimates/pricing_correction.html", version=version, estimate=estimate,
                               econ=_project_economics(version), error=str(exc), back=back,
                               return_to=from_request() or ""), 400
    if not done["changed"]:
        flash("Project pricing unchanged.", "success")
    else:
        parts = ["Project pricing saved and the estimate recalculated."]
        if done["rerated"]:
            parts.append(f"{done['rerated']} labour line{'s' if done['rerated'] != 1 else ''} now at the new rate.")
        if done["repriced"]:
            parts.append("Pricing re-applied: the customer estimate and proposal use the new figures.")
        elif done["rerated"] and not done["reapproved"]:
            parts.append("Approve the costing and apply pricing to bring the customer documents up to date.")
        flash(" ".join(parts), "success")
    return redirect(back)


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/apply-org-pricing",
    methods=["POST"],
)
def apply_org_pricing(id, version_id):
    estimate, version = _get_estimate_version(id, version_id)
    actor = signed_in_approver()
    override_id = request.form.get("pricing_policy_override_id", type=int)
    reason = request.form.get("pricing_override_reason", "").strip()
    try:
        from app.services.pricing_engine import (
            PricingEngineError,
            apply_resolved_pricing_to_version,
            set_estimate_pricing_override,
        )

        if override_id:
            set_estimate_pricing_override(
                version, override_id, actor=actor, reason=reason
            )
        apply_resolved_pricing_to_version(version, actor=actor)
        db.session.commit()
        flash("Organization pricing policy applied to this version.", "success")
    except Exception as exc:
        from app.services.pricing_engine import PricingEngineError

        db.session.rollback()
        if isinstance(exc, (PricingEngineError, EstimateServiceError, EstimateCostingError)):
            flash(str(exc), "error")
        else:
            raise
    from app.services.return_path import from_request

    back = from_request()  # Review Pricing & Prepare Proposal (Guided Estimating)
    if back:
        return redirect(back)
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/approve-all-costing",
    methods=["POST"],
)
def approve_all_costing_route(id, version_id):
    estimate, version = _get_estimate_version(id, version_id)
    actor = signed_in_approver()
    try:
        approve_all_costing(version, actor=actor, user_id=getattr(current_user, "id", None))
        flash("Costing approved for this version.", "success")
    except EstimateCostingError as exc:
        db.session.rollback()
        codes = ", ".join(exc.block_codes) if exc.block_codes else str(exc)
        flash(str(exc) if not exc.block_codes else f"{exc} ({codes})", "error")
    except EstimateServiceError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    from app.services.return_path import from_request

    back = from_request()  # Review Pricing & Prepare Proposal (Guided Estimating)
    if back:
        return redirect(back)
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/sections/new",
    methods=["POST"],
)
def create_section_route(id, version_id):
    estimate, version = _get_estimate_version(id, version_id)
    form = {
        "name": request.form.get("name", "").strip(),
        "description": request.form.get("description", "").strip(),
    }

    try:
        create_section(
            version,
            name=form["name"],
            description=form["description"],
        )
    except EstimateServiceError as exc:
        flash(str(exc), "error")
        return _render_builder(estimate, version, section_form=form)

    flash("Section added.", "success")
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/sections/<int:section_id>/edit",
    methods=["POST"],
)
def edit_section_route(id, version_id, section_id):
    estimate, version, section = _get_section(id, version_id, section_id)
    form = {
        "name": request.form.get("name", "").strip(),
        "description": request.form.get("description", "").strip(),
    }

    try:
        update_section(
            section,
            name=form["name"],
            description=form["description"],
        )
    except EstimateServiceError as exc:
        flash(str(exc), "error")
        return _render_builder(
            estimate,
            version,
            editing_section_id=section.id,
            section_edit_form=form,
        )

    flash("Section updated.", "success")
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/sections/<int:section_id>/delete",
    methods=["POST"],
)
def delete_section_route(id, version_id, section_id):
    estimate, version, section = _get_section(id, version_id, section_id)

    try:
        delete_section(section)
    except EstimateServiceError as exc:
        flash(str(exc), "error")
        return redirect(
            url_for("estimates.view_version", id=estimate.id, version_id=version.id)
        )

    flash("Section deleted.", "success")
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/sections/reorder",
    methods=["POST"],
)
def reorder_sections_route(id, version_id):
    estimate, version = _get_estimate_version(id, version_id)
    section_id = request.form.get("section_id", type=int)
    direction = request.form.get("direction", "").strip()
    section = EstimateSection.query.filter_by(
        id=section_id,
        estimate_version_id=version.id,
    ).first_or_404()

    try:
        reorder_section(section, direction)
    except EstimateServiceError as exc:
        flash(str(exc), "error")

    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/sections/<int:section_id>/items/new",
    methods=["POST"],
)
def create_line_item_route(id, version_id, section_id):
    estimate, version, section = _get_section(id, version_id, section_id)
    line_type = request.form.get("line_type", "").strip()
    form = {key: request.form.get(key, "").strip() for key in request.form.keys()}

    try:
        if line_type == "Cost Item":
            add_cost_item_line(
                section,
                cost_item_id=request.form.get("cost_item_id", type=int),
                quantity=form.get("quantity", "1"),
                waste_percent=form.get("waste_percent", "0"),
                notes=form.get("notes"),
                organization_id=get_current_organization_id(),
            )
        elif line_type == "Assembly":
            add_assembly_line(
                section,
                assembly_id=request.form.get("assembly_id", type=int),
                quantity=form.get("quantity", "1"),
                waste_percent=form.get("waste_percent", "0"),
                notes=form.get("notes"),
                organization_id=get_current_organization_id(),
            )
        elif line_type in ("Custom", "Allowance"):
            add_manual_line(
                section,
                line_type=line_type,
                description=form.get("description", ""),
                quantity=form.get("quantity", "1"),
                unit=form.get("unit", ""),
                unit_cost=form.get("unit_cost", "0"),
                waste_percent=form.get("waste_percent", "0"),
                markup_percent=form.get("markup_percent", "0"),
                code=form.get("code"),
                notes=form.get("notes"),
            )
        else:
            raise EstimateServiceError("Select a valid line type.")
    except EstimateServiceError as exc:
        flash(str(exc), "error")
        return _render_builder(
            estimate,
            version,
            line_form=form,
            line_form_section_id=section.id,
        )

    flash("Line item added.", "success")
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/sections/<int:section_id>/items/<int:item_id>/edit",
    methods=["POST"],
)
def edit_line_item_route(id, version_id, section_id, item_id):
    estimate, version, section, item = _get_line_item(
        id,
        version_id,
        section_id,
        item_id,
    )
    form = {
        "code": request.form.get("code", "").strip(),
        "description": request.form.get("description", "").strip(),
        "quantity": request.form.get("quantity", "").strip(),
        "unit": request.form.get("unit", "").strip(),
        "unit_cost": request.form.get("unit_cost", "").strip(),
        "waste_percent": request.form.get("waste_percent", "").strip(),
        "markup_percent": request.form.get("markup_percent", "").strip(),
        "notes": request.form.get("notes", "").strip(),
        "costing_override_reason": request.form.get(
            "costing_override_reason", ""
        ).strip(),
    }

    try:
        update_line_item(
            item,
            code=form["code"],
            description=form["description"],
            quantity=form["quantity"],
            unit=form["unit"],
            unit_cost=form["unit_cost"],
            waste_percent=form["waste_percent"],
            markup_percent=form["markup_percent"],
            notes=form["notes"],
            costing_override_reason=form["costing_override_reason"],
            actor=signed_in_approver(),
        )
    except EstimateServiceError as exc:
        flash(str(exc), "error")
        return _render_builder(
            estimate,
            version,
            editing_item_id=item.id,
            item_edit_form=form,
        )

    flash("Line item updated.", "success")
    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/sections/<int:section_id>/items/<int:item_id>/delete",
    methods=["POST"],
)
def delete_line_item_route(id, version_id, section_id, item_id):
    estimate, version, section, item = _get_line_item(
        id,
        version_id,
        section_id,
        item_id,
    )

    try:
        delete_line_item(item)
    except EstimateServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("Line item deleted.", "success")

    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )


@estimates_bp.route(
    "/<int:id>/versions/<int:version_id>/sections/<int:section_id>/items/reorder",
    methods=["POST"],
)
def reorder_line_items_route(id, version_id, section_id):
    estimate, version, section = _get_section(id, version_id, section_id)
    item_id = request.form.get("item_id", type=int)
    direction = request.form.get("direction", "").strip()
    item = EstimateLineItem.query.filter_by(
        id=item_id,
        estimate_section_id=section.id,
    ).first_or_404()

    try:
        reorder_line_item(item, direction)
    except EstimateServiceError as exc:
        flash(str(exc), "error")

    return redirect(
        url_for("estimates.view_version", id=estimate.id, version_id=version.id)
    )
