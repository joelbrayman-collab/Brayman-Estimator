import hashlib
import json
import uuid
from datetime import datetime
from app.services.local_time import local_today

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from app.services.time_entry import customer_projects_only  # Shop / Company Work has no change order
from app.models import Estimate, EstimateVersion, Project
from app.project_controls import repository as repo
from app import db
from app.project_controls.models import CHANGE_ORDER_STATUSES, ChangeOrder, ChangeOrderItem
from app.project_controls.pdf import (
    generate_change_order_pdf,
    sanitize_change_order_filename,
)
from app.services.auth import form_actor
from app.services.organizations import get_current_organization_id
from app.services.shared_api import get_organization_project
from app.services.signing import overlay_for_change_order, overlays_for_change_orders
from app.project_controls.services import (
    ChangeOrderServiceError,
    add_change_order_item,
    as_decimal,
    terms_lock,
    create_change_order,
    delete_change_order_item,
    form_approved_internal_direct_cost,
    project_default_tax_percent,
    update_change_order,
    update_change_order_item,
    update_change_order_status,
)
from app.services.work_scope import change_order_is_extra_work

CHANGE_ORDER_PROJECT_MISMATCH = "That project is not the project for this change order."

from app.project_controls.services import STALE_CHANGE_ORDER  # noqa: E402

project_controls_bp = Blueprint("project_controls", __name__)


@project_controls_bp.app_context_processor
def _co_revision_helper():
    from app.project_controls.services import change_order_revision

    return {"co_revision": change_order_revision}


@project_controls_bp.context_processor
def _change_order_cost_kinds():
    """The cost types a change-order line can have (ruling 4, 2 Nov 2026): the estimate engine's own."""
    from app.services.pricing_engine import COST_KIND_LABELS, COST_KINDS

    return {"cost_kind_options": [(k, COST_KIND_LABELS[k]) for k in COST_KINDS], "cost_kind_labels": COST_KIND_LABELS}


def _signer_prefill(change_order, organization_id):
    """The customer who accepted this project's proposal, to fill in the change order signer
    (as the contract form already does). Read-only; the office can change both fields."""
    from app.models.proposal import Proposal
    from app.models.proposal_acceptance import ProposalAcceptance

    row = (ProposalAcceptance.query.join(Proposal, ProposalAcceptance.proposal_id == Proposal.id)
           .join(Estimate, Proposal.estimate_id == Estimate.id)
           .filter(Estimate.project_id == change_order.project_id, ProposalAcceptance.organization_id == organization_id)
           .order_by(ProposalAcceptance.accepted_at.desc(), ProposalAcceptance.id.desc()).first())
    return {"name": row.accepted_name, "email": row.accepted_email or ""} if row is not None else None


def _parse_date(value):
    value = (value or "").strip()
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").date()


def _parse_datetime_start(value):
    d = _parse_date(value)
    if d is None:
        return None
    return datetime.combine(d, datetime.min.time())


def _parse_datetime_end(value):
    d = _parse_date(value)
    if d is None:
        return None
    return datetime.combine(d, datetime.max.time())


def _operating_project_id():
    return request.args.get("project_id", type=int)


def _next_view():
    return (request.args.get("next") or request.form.get("next") or "").strip()


def _change_order_cancel_url(*, operating_project_id=None, next_view=""):
    if next_view == "hub" and operating_project_id:
        return url_for("projects.view_project", id=operating_project_id)
    if operating_project_id:
        return url_for(
            "project_controls.list_change_orders", project_id=operating_project_id
        )
    return url_for("project_controls.list_change_orders")


def _form_from_change_order(change_order):
    return {
        "title": change_order.title,
        "description": change_order.description or "",
        "reason": change_order.reason or "",
        "status": change_order.status,
        "requested_by": change_order.requested_by or "",
        "requested_date": (
            change_order.requested_date.isoformat()
            if change_order.requested_date
            else ""
        ),
        "project_id": str(change_order.project_id),
        "estimate_version_id": (
            str(change_order.estimate_version_id)
            if change_order.estimate_version_id
            else ""
        ),
        "markup_percent": f"{change_order.markup_percent:.2f}",
        "tax_percent": f"{change_order.tax_percent:.2f}",
        "notes": change_order.notes or "",
        "approved_internal_direct_cost": (
            ""
            if change_order.approved_internal_direct_cost is None
            else f"{change_order.approved_internal_direct_cost:.2f}"
        ),
    }


@project_controls_bp.route("/project-controls/change-orders/")
@project_controls_bp.route("/project-controls/change-orders")
def list_change_orders():
    project_id = request.args.get("project_id", type=int)
    status = (request.args.get("status") or "").strip() or None
    search = (request.args.get("q") or "").strip() or None
    date_from = _parse_datetime_start(request.args.get("date_from"))
    date_to = _parse_datetime_end(request.args.get("date_to"))

    change_orders = repo.list_change_orders(
        project_id=project_id,
        status=status,
        date_from=date_from,
        date_to=date_to,
        search=search,
    )
    projects = customer_projects_only(Project.query.filter_by(organization_id=get_current_organization_id())).order_by(Project.name).all()
    signing_overlays = overlays_for_change_orders(
        get_current_organization_id(), [row.id for row in change_orders]
    )
    return render_template(
        "project_controls/change_orders/list.html",
        change_orders=change_orders,
        signing_overlays=signing_overlays,
        projects=projects,
        statuses=CHANGE_ORDER_STATUSES,
        filters={
            "project_id": project_id or "",
            "status": status or "",
            "q": search or "",
            "date_from": request.args.get("date_from") or "",
            "date_to": request.args.get("date_to") or "",
        },
    )


def _co_submission(org_id, project_id, activity_id, actor_id, form):
    """Claim a served form before saving its order and pricing audit in one transaction."""
    from app.models import PricingAuditEvent
    from app.services.company_claim import claim_company

    token = form.get("submission_token", "").strip()
    if not token:
        return None, None  # Legacy callers without a served form.
    fields = ("title", "description", "reason", "requested_by", "requested_date",
              "markup_percent", "tax_percent", "status", "notes", "approved_internal_direct_cost")
    payload = [project_id, activity_id, actor_id, [form.get(k) for k in fields]]
    key = hashlib.sha256(token.encode()).hexdigest()
    fingerprint = hashlib.sha256(json.dumps(payload).encode()).hexdigest()
    detail = key + ":" + fingerprint
    claim_company(org_id)
    prior = PricingAuditEvent.query.filter_by(
        organization_id=org_id, entity_type="change_order", event_type="CHANGE_ORDER_CREATED",
    ).filter(PricingAuditEvent.detail.startswith(key + ":")).first()
    if prior is None:
        return None, detail
    if prior.detail == detail:
        order = ChangeOrder.query.filter_by(id=prior.entity_id, organization_id=org_id).first()
        if order is not None and (project_id is None or order.project_id == project_id):
            return order, None
    raise ChangeOrderServiceError("This form was already used. Open a new change order to save different details.")


def _render_change_order_form(
    *,
    form,
    projects,
    extra_work_activity_id=None,
    change_order=None,
    estimate=None,
    version=None,
    operating_project_id=None,
    lock_project=False,
    next_view="",
):
    return render_template(
        "project_controls/change_orders/form.html",
        form=form,
        projects=projects,
        statuses=CHANGE_ORDER_STATUSES,
        change_order=change_order,
        estimate=estimate,
        version=version,
        extra_work_activity_id=extra_work_activity_id,
        operating_project_id=operating_project_id,
        lock_project=lock_project,
        next_view=next_view,
        form_token=(form.get("submission_token") if form is not None and hasattr(form, "get") else None) or uuid.uuid4().hex,
        is_extra_work=(
            extra_work_activity_id is not None
            or (
                change_order is not None
                and change_order_is_extra_work(change_order)
            )
        ),
        approved_internal_cost_frozen=(
            change_order is not None
            and change_order.status in ("Approved", "Invoiced")
        ),
        terms_lock=terms_lock(change_order) if change_order is not None else None,
        cancel_url=_change_order_cancel_url(
            operating_project_id=operating_project_id,
            next_view=next_view,
        ),
    )


@project_controls_bp.route("/project-controls/change-orders/new", methods=["GET", "POST"])
def create_change_order_route():
    org_id = get_current_organization_id()
    projects = customer_projects_only(Project.query.filter_by(organization_id=org_id)).order_by(Project.name).all()
    if not projects:
        flash("Create a project before adding a change order.", "error")
        return redirect(url_for("projects.create_project"))

    operating_project_id = _operating_project_id()
    next_view = _next_view()
    bound_project = (
        get_organization_project(org_id, operating_project_id)
        if operating_project_id
        else None
    )
    extra_work_activity_id = request.args.get("extra_work_activity_id", type=int) or request.form.get(
        "extra_work_activity_id", type=int
    )
    lock_project = bound_project is not None

    if request.method == "POST":
        from flask_login import current_user

        from app.services.work_scope import (
            WorkScopeError,
            actor_name,
            create_change_order_from_extra_work,
        )

        posted_id = request.form.get("project_id", type=int)
        try:
            if operating_project_id:
                if bound_project is None:
                    raise ChangeOrderServiceError("Project not found.")
                if posted_id != bound_project.id:
                    raise ChangeOrderServiceError(CHANGE_ORDER_PROJECT_MISMATCH)
                project = bound_project
            else:
                project = get_organization_project(org_id, posted_id) if posted_id else None
            if posted_id is not None and project is None:
                raise ChangeOrderServiceError("Project not found.")
            earlier, receipt = _co_submission(
                org_id, posted_id, extra_work_activity_id, current_user.id, request.form
            )
            if earlier is not None:
                destination = url_for("project_controls.view_change_order", id=earlier.id)
                db.session.rollback()
                flash("That change order was already saved. Nothing was added twice.", "success")
                return redirect(destination)
            if extra_work_activity_id:
                change_order, _linked = create_change_order_from_extra_work(
                    project_work_activity_id=extra_work_activity_id,
                    title=request.form.get("title", ""),
                    description=request.form.get("description", ""),
                    reason=request.form.get("reason", ""),
                    requested_by=form_actor("requested_by"),
                    requested_date=_parse_date(request.form.get("requested_date")),
                    markup_percent=request.form.get("markup_percent") or 0,
                    tax_percent=request.form.get("tax_percent") or None,
                    notes=request.form.get("notes", ""),
                    status=request.form.get("status") or "Draft",
                    actor_user_id=getattr(current_user, "id", None),
                    actor_display_name=actor_name(current_user),
                    organization_id=org_id,
                    project=project,
                    commit=False,
                    link_reason="Extra work linked when the change order was created.",
                    approved_internal_direct_cost=form_approved_internal_direct_cost(
                        request.form
                    ),
                )
            else:
                change_order = create_change_order(
                    project=project,
                    commit=False,
                    title=request.form.get("title", ""),
                    description=request.form.get("description", ""),
                    reason=request.form.get("reason", ""),
                    requested_by=form_actor("requested_by"),
                    requested_date=_parse_date(request.form.get("requested_date")),
                    markup_percent=request.form.get("markup_percent") or 0,
                    tax_percent=request.form.get("tax_percent") or None,
                    notes=request.form.get("notes", ""),
                    status=request.form.get("status") or "Draft",
                    organization_id=org_id,
                )
            if receipt:
                from app.services.pricing_engine import record_pricing_audit

                record_pricing_audit(
                    "CHANGE_ORDER_CREATED", "change_order", change_order.id,
                    actor=actor_name(current_user), detail=receipt, organization_id=org_id,
                )
            db.session.commit()
        except (ChangeOrderServiceError, WorkScopeError, ValueError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return _render_change_order_form(
                form=request.form,
                projects=projects,
                extra_work_activity_id=extra_work_activity_id,
                operating_project_id=operating_project_id if bound_project else None,
                lock_project=lock_project,
                next_view=next_view,
            )

        flash("Change order created. Add line items, then set status to Pending Approval or click 'Email Review Link to Ben'.", "success")
        detail_kwargs = {"id": change_order.id}
        if next_view == "hub":
            detail_kwargs["next"] = "hub"
        return redirect(url_for("project_controls.view_change_order", **detail_kwargs))

    form = {
        "title": "",
        "description": "",
        "reason": "",
        "status": "Draft",
        "requested_by": "",
        "requested_date": local_today().isoformat(),
        "project_id": str(bound_project.id) if bound_project else "",
        "markup_percent": "0.00",
        # The project's established rate (accepted proposal / estimate / organization), never a silent 0 %.
        # With no project chosen yet the field stays blank and the chosen project's rate is used.
        "tax_percent": f"{project_default_tax_percent(bound_project):.2f}" if bound_project else "",
        "notes": "",
    }
    return _render_change_order_form(
        form=form,
        projects=projects,
        extra_work_activity_id=extra_work_activity_id,
        operating_project_id=operating_project_id if bound_project else None,
        lock_project=lock_project,
        next_view=next_view,
    )


@project_controls_bp.route(
    "/estimates/<int:estimate_id>/versions/<int:version_id>/change-orders/new",
    methods=["GET", "POST"],
)
def create_from_estimate_version(estimate_id, version_id):
    org_id = get_current_organization_id()
    estimate = (
        Estimate.query.join(Project, Estimate.project_id == Project.id)
        .filter(Estimate.id == estimate_id, Project.organization_id == org_id)
        .first_or_404()
    )
    version = EstimateVersion.query.filter_by(
        id=version_id,
        estimate_id=estimate.id,
    ).first_or_404()
    project = estimate.project
    projects = customer_projects_only(Project.query.filter_by(organization_id=org_id)).order_by(Project.name).all()

    if request.method == "POST":
        copy_lines = request.form.get("copy_estimate_lines") == "on"
        try:
            change_order = create_change_order(
                project=project,
                title=request.form.get("title")
                or f"Change Order — {estimate.estimate_number}",
                description=request.form.get("description")
                or version.revision_reason
                or estimate.title,
                reason=request.form.get("reason", ""),
                requested_by=form_actor("requested_by"),
                requested_date=_parse_date(request.form.get("requested_date")),
                estimate_version=version,
                markup_percent=request.form.get("markup_percent")
                or (
                    0
                    if getattr(version, "pricing_snapshot", None)
                    else version.overhead_percent
                )
                or 0,
                tax_percent=request.form.get("tax_percent") or version.tax_percent or 0,
                notes=request.form.get("notes", ""),
                copy_estimate_lines=copy_lines,
                status=request.form.get("status") or "Draft",
                organization_id=org_id,
            )
        except (ChangeOrderServiceError, ValueError) as exc:
            flash(str(exc), "error")
            form = request.form
            return render_template(
                "project_controls/change_orders/form.html",
                form=form,
                projects=projects,
                statuses=CHANGE_ORDER_STATUSES,
                change_order=None,
                estimate=estimate,
                version=version,
            )

        if change_order.status == "Pending Approval" and change_order.items:
            from flask_login import current_user
            from app.services.change_order_review import send_change_order_review_notice_result

            notice = send_change_order_review_notice_result(
                change_order,
                creator_user_id=getattr(current_user, "id", None),
                creator_email=getattr(current_user, "email", None),
                sender_name=getattr(current_user, "name", None) or getattr(current_user, "email", None),
            )
            if notice.sent:
                flash(
                    f"Change order created from estimate version and review link emailed to {notice.recipient_email}.",
                    "success",
                )
            else:
                flash(
                    f"Change order created from estimate version, but Ben was NOT emailed ({notice.error}). Use 'Email Review Link to Ben' to retry.",
                    "error",
                )
        else:
            flash("Change order created from estimate version.", "success")
        return redirect(
            url_for("project_controls.view_change_order", id=change_order.id)
        )

    snapshot = getattr(version, "pricing_snapshot", None)
    form = {
        "title": f"Change Order — {estimate.estimate_number} {version.display_label}",
        "description": version.revision_reason or estimate.title or "",
        "reason": "",
        "status": "Draft",
        "requested_by": "",
        "requested_date": local_today().isoformat(),
        "project_id": str(project.id),
        "markup_percent": (
            "0.00" if snapshot else f"{version.overhead_percent:.2f}"
        ),
        "tax_percent": f"{(snapshot.tax_percent if snapshot else version.tax_percent):.2f}",
        "notes": "",
        "copy_estimate_lines": "",
    }
    return render_template(
        "project_controls/change_orders/form.html",
        form=form,
        projects=projects,
        statuses=CHANGE_ORDER_STATUSES,
        change_order=None,
        estimate=estimate,
        version=version,
    )


@project_controls_bp.route("/project-controls/change-orders/<int:id>")
def view_change_order(id):
    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    tab = (request.args.get("tab") or "overview").strip().lower()
    if tab not in {"overview", "items", "notes", "history"}:
        tab = "overview"
    editing_item_id = request.args.get("edit_item", type=int)
    item_edit_form = None
    if editing_item_id:
        item = next(
            (row for row in change_order.items if row.id == editing_item_id),
            None,
        )
        if item:
            item_edit_form = {
                "description": item.description,
                "quantity": f"{item.quantity}",
                "unit": item.unit,
                "unit_price": f"{item.unit_price}",
                "entry_type": "credit" if item.unit_price < 0 else "charge",
            }
        else:
            editing_item_id = None

    organization_id = getattr(g, "organization_id", None) or get_current_organization_id()
    signing_overlay = overlay_for_change_order(change_order.id, organization_id)
    invitation_url = ""
    if (
        signing_overlay.request_id
        and session.get("signing_invitation_request_id") == signing_overlay.request_id
    ):
        invitation_url = session.get("signing_invitation_url") or ""

    next_view = _next_view()
    from app.services import guided_estimating as G
    from app.services import work_packages as WP
    from app.services.change_order_meta import (
        count_project_supporting_invoices_and_receipts,
        get_include_receipts_and_invoices,
        list_extra_pdfs,
        list_change_order_history,
    )
    from app.services.change_order_review import (
        change_order_review_status_summary,
        is_change_order_sent,
    )

    package_options = [(p.id, p.display_name) for p in WP.packages(G.get_guided(organization_id, change_order.project_id))]
    return render_template(
        "project_controls/change_orders/detail.html",
        package_options=package_options,
        package_names=dict(package_options),
        change_order=change_order,
        tab=tab,
        statuses=CHANGE_ORDER_STATUSES,
        editing_item_id=editing_item_id,
        item_edit_form=item_edit_form,
        signing_overlay=signing_overlay,
        invitation_url=invitation_url,
        signer_prefill=_signer_prefill(change_order, organization_id),
        extra_work=change_order_is_extra_work(change_order),
        approved_internal_cost_frozen=change_order.status in ("Approved", "Invoiced"),
        terms_lock=terms_lock(change_order),
        include_receipts=get_include_receipts_and_invoices(change_order),
        supporting_count=count_project_supporting_invoices_and_receipts(change_order),
        extra_pdfs=list_extra_pdfs(change_order),
        co_history=list_change_order_history(change_order),
        co_sent_locked=is_change_order_sent(change_order.id, organization_id),
        review_status=change_order_review_status_summary(
            change_order,
            organization_id,
            signing_overlay=signing_overlay,
        ),
        fixed_back_url=url_for("project_controls.list_change_orders"),
        next_view=next_view,
        back_url=(
            url_for("projects.view_project", id=change_order.project_id)
            if next_view == "hub"
            else url_for("project_controls.list_change_orders")
        ),
    )


def _flash_pending_approval_review_notice(change_order, *, previous_status, base_message):
    if change_order.status != "Pending Approval" or previous_status == "Pending Approval":
        flash(base_message, "success")
        return
    if not change_order.items:
        flash(
            f'{base_message} Ben was NOT emailed because there are no line items yet. Add line items and click "Email Review Link to Ben".',
            "error",
        )
        return
    from flask_login import current_user
    from app.services.change_order_review import send_change_order_review_notice_result

    notice = send_change_order_review_notice_result(
        change_order,
        creator_user_id=getattr(current_user, "id", None),
        creator_email=getattr(current_user, "email", None),
        sender_name=getattr(current_user, "name", None) or getattr(current_user, "email", None),
    )
    if notice.sent:
        flash(
            f"{base_message} Review link emailed to {notice.recipient_email}.",
            "success",
        )
    else:
        flash(
            f'{base_message} Ben was NOT emailed ({notice.error}). Use "Email Review Link to Ben" to retry.',
            "error",
        )


@project_controls_bp.route("/project-controls/change-orders/<int:id>/edit", methods=["GET", "POST"])
def edit_change_order(id):
    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    projects = customer_projects_only(Project.query.filter_by(organization_id=get_current_organization_id())).order_by(Project.name).all()

    if request.method == "POST":
        previous_status = change_order.status
        try:
            update_change_order(
                change_order,
                title=request.form.get("title", ""),
                description=request.form.get("description", ""),
                reason=request.form.get("reason", ""),
                requested_by=form_actor("requested_by"),
                requested_date=_parse_date(request.form.get("requested_date")),
                project_id=request.form.get("project_id", type=int),
                markup_percent=request.form.get("markup_percent") or 0,
                tax_percent=request.form.get("tax_percent") or 0,
                notes=request.form.get("notes", ""),
                status=request.form.get("status") or change_order.status,
                approved_internal_direct_cost=form_approved_internal_direct_cost(
                    request.form
                ),
                seen_revision=request.form.get("seen_revision", ""),
            )
        except (ChangeOrderServiceError, ValueError) as exc:
            flash(str(exc), "error")
            if str(exc) == STALE_CHANGE_ORDER:   # never show the old typing again under the new terms: open the page as it is now
                return redirect(url_for("project_controls.edit_change_order", id=change_order.id))
            return _render_change_order_form(
                form=request.form,
                projects=projects,
                change_order=change_order,
                lock_project=True,
                operating_project_id=change_order.project_id,
            )
        _flash_pending_approval_review_notice(
            change_order,
            previous_status=previous_status,
            base_message="Change order updated.",
        )
        return redirect(url_for("project_controls.view_change_order", id=change_order.id))

    return _render_change_order_form(
        form=_form_from_change_order(change_order),
        projects=projects,
        change_order=change_order,
        lock_project=True,
        operating_project_id=change_order.project_id,
    )


@project_controls_bp.route("/project-controls/change-orders/<int:id>/status", methods=["POST"])
def update_status(id):
    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    previous_status = change_order.status
    try:
        update_change_order_status(
            change_order,
            request.form.get("status", "").strip(),
            approved_internal_direct_cost=form_approved_internal_direct_cost(
                request.form
            ),
            seen_revision=request.form.get("seen_revision", ""),
        )
    except ChangeOrderServiceError as exc:
        flash(str(exc), "error")
    else:
        _flash_pending_approval_review_notice(
            change_order,
            previous_status=previous_status,
            base_message=f'Status set to "{change_order.status}".',
        )
    return redirect(url_for("project_controls.view_change_order", id=change_order.id))


def _signed_unit_price(raw_price, entry_type):
    from app.project_controls.services import signed_line_price

    return signed_line_price(raw_price, entry_type)


@project_controls_bp.route("/project-controls/change-orders/<int:id>/items/new", methods=["POST"])
def add_item(id):
    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    try:
        add_change_order_item(
            change_order,
            description=request.form.get("description", ""),
            quantity=request.form.get("quantity") or 1,
            unit=request.form.get("unit") or "ea",
            unit_price=_signed_unit_price(
                request.form.get("unit_price"),
                request.form.get("entry_type"),
            ),
            guided_stage_id=request.form.get("guided_stage_id", type=int) or None,
            cost_kind=request.form.get("cost_kind", ""),
            seen_revision=request.form.get("seen_revision", ""),
        )
    except ChangeOrderServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("Line item added.", "success")
    return redirect(
        url_for("project_controls.view_change_order", id=change_order.id, tab="items")
    )


@project_controls_bp.route(
    "/project-controls/change-orders/<int:id>/items/<int:item_id>/edit",
    methods=["POST"],
)
def edit_item(id, item_id):
    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    item = ChangeOrderItem.query.filter_by(
        id=item_id,
        change_order_id=change_order.id,
    ).first_or_404()
    try:
        update_change_order_item(
            item,
            description=request.form.get("description"),
            quantity=request.form.get("quantity"),
            unit=request.form.get("unit"),
            unit_price=_signed_unit_price(
                request.form.get("unit_price"),
                request.form.get("entry_type"),
            ),
            cost_kind=request.form.get("cost_kind", "") if "cost_kind" in request.form else Ellipsis,
            seen_revision=request.form.get("seen_revision", ""),
        )
    except ChangeOrderServiceError as exc:
        flash(str(exc), "error")
        if str(exc) == STALE_CHANGE_ORDER:   # open the items as they are now, not the old typing under the new lines
            return redirect(url_for("project_controls.view_change_order", id=change_order.id, tab="items"))
        organization_id = getattr(g, "organization_id", None) or get_current_organization_id()
        return render_template(
            "project_controls/change_orders/detail.html",
            change_order=change_order,
            tab="items",
            statuses=CHANGE_ORDER_STATUSES,
            editing_item_id=item.id,
            item_edit_form={
                "description": request.form.get("description", ""),
                "quantity": request.form.get("quantity", ""),
                "unit": request.form.get("unit", ""),
                "unit_price": request.form.get("unit_price", ""),
                "entry_type": request.form.get("entry_type", "charge"),
            },
            signing_overlay=overlay_for_change_order(change_order.id, organization_id),
            invitation_url="",
            signer_prefill=_signer_prefill(change_order, organization_id),
            terms_lock=terms_lock(change_order),
            fixed_back_url=url_for("project_controls.list_change_orders"),
        )
    flash("Line item updated.", "success")
    return redirect(
        url_for("project_controls.view_change_order", id=change_order.id, tab="items")
    )


@project_controls_bp.route(
    "/project-controls/change-orders/<int:id>/send-review-notice",
    methods=["POST"],
)
def send_review_notice_route(id):
    from flask_login import current_user
    from app.services.change_order_review import send_change_order_review_notice_result

    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    notice = send_change_order_review_notice_result(
        change_order,
        creator_user_id=getattr(current_user, "id", None),
        creator_email=getattr(current_user, "email", None),
        sender_name=getattr(current_user, "name", None) or getattr(current_user, "email", None),
        reviewer_email=request.form.get("reviewer_email") or None,
        reviewer_name=request.form.get("reviewer_name") or None,
    )
    if not notice.sent:
        flash(
            f"Ben was NOT emailed ({notice.error}). Check reviewer/email settings and retry.",
            "error",
        )
    else:
        flash(f"Review & send link emailed to {notice.recipient_email}.", "success")
    return redirect(url_for("project_controls.view_change_order", id=change_order.id))


@project_controls_bp.route(
    "/project-controls/change-orders/<int:id>/items/<int:item_id>/delete",
    methods=["POST"],
)
def delete_item(id, item_id):
    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    item = ChangeOrderItem.query.filter_by(
        id=item_id,
        change_order_id=change_order.id,
    ).first_or_404()
    try:
        delete_change_order_item(item, seen_revision=request.form.get("seen_revision", ""))
    except ChangeOrderServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("Line item deleted.", "success")
    return redirect(
        url_for("project_controls.view_change_order", id=change_order.id, tab="items")
    )


@project_controls_bp.route(
    "/project-controls/change-orders/<int:id>/toggle-receipts",
    methods=["POST"],
)
def toggle_change_order_receipts(id):
    from flask_login import current_user
    from app.services.change_order_meta import set_include_receipts_and_invoices
    from app.services.change_order_review import is_change_order_sent
    from app.services.work_scope import actor_name

    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    organization_id = getattr(g, "organization_id", None) or get_current_organization_id()
    if is_change_order_sent(change_order.id, organization_id):
        flash("This change order has already been sent; attachments are locked.", "error")
        return redirect(url_for("project_controls.view_change_order", id=change_order.id))
    enabled = (
        (request.form.get("include_receipts_and_invoices") or "").strip().lower()
        in {"1", "yes", "on", "true"}
    )
    set_include_receipts_and_invoices(
        change_order,
        enabled,
        actor=actor_name(current_user),
    )
    if enabled:
        flash("Supplier receipts and invoices will be attached to this Change Order PDF and CaliSIGN package.", "success")
    else:
        flash("Supplier receipts and invoices will NOT be attached to this Change Order.", "success")
    return redirect(url_for("project_controls.view_change_order", id=change_order.id))


@project_controls_bp.route("/project-controls/change-orders/<int:id>/attachments", methods=["POST"])
def add_change_order_attachment(id):
    from flask_login import current_user
    from app.services.change_order_meta import ExtraPdfError, add_extra_pdf
    from app.services.change_order_review import is_change_order_sent
    from app.services.work_scope import actor_name

    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    organization_id = getattr(g, "organization_id", None) or get_current_organization_id()
    back = redirect(url_for("project_controls.view_change_order", id=change_order.id))
    if is_change_order_sent(change_order.id, organization_id):
        flash("This change order has already been sent; attachments are locked.", "error")
        return back
    upload = request.files.get("attachment")
    if upload is None or not upload.filename:
        flash("Choose a PDF or a picture to attach.", "error")
        return back
    try:
        entry = add_extra_pdf(change_order, filename=upload.filename, data=upload.read(MAX_EXTRA_READ + 1),
                              actor=actor_name(current_user))
    except ExtraPdfError as exc:
        flash(str(exc), "error")
        return back
    flash(f"'{entry['filename']}' will be attached to this Change Order PDF and CaliSIGN package.", "success")
    return back


@project_controls_bp.route("/project-controls/change-orders/<int:id>/attachments/<attachment_id>/remove", methods=["POST"])
def remove_change_order_attachment(id, attachment_id):
    from flask_login import current_user
    from app.services.change_order_meta import remove_extra_pdf
    from app.services.change_order_review import is_change_order_sent
    from app.services.work_scope import actor_name

    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    organization_id = getattr(g, "organization_id", None) or get_current_organization_id()
    if is_change_order_sent(change_order.id, organization_id):
        flash("This change order has already been sent; attachments are locked.", "error")
    elif remove_extra_pdf(change_order, attachment_id, actor=actor_name(current_user)):
        flash("Attached PDF removed.", "success")
    return redirect(url_for("project_controls.view_change_order", id=change_order.id))


@project_controls_bp.route("/project-controls/change-orders/<int:id>/attachments/<attachment_id>")
def view_change_order_attachment(id, attachment_id):
    from io import BytesIO
    from app.services.change_order_meta import extra_pdf_bytes, list_extra_pdfs

    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    raw = extra_pdf_bytes(change_order, attachment_id)
    if raw is None:
        abort(404)
    name = next((a["filename"] for a in list_extra_pdfs(change_order) if a.get("id") == attachment_id), "attachment.pdf")
    return send_file(BytesIO(raw), mimetype="application/pdf", download_name=name)


MAX_EXTRA_READ = 40 * 1024 * 1024


@project_controls_bp.route("/project-controls/change-orders/<int:id>/pdf")
def download_change_order_pdf(id):
    from io import BytesIO
    from app import db
    from app.models.signing import SigningRequest
    from app.services.change_order_review import SENT_SIGNING_STATUSES
    from app.services.signing import retrieve_frozen_artifact_bytes

    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    organization_id = getattr(g, "organization_id", None) or get_current_organization_id()
    overlay = overlay_for_change_order(change_order.id, organization_id)
    if overlay.request_id is not None and overlay.request_status == "EXECUTED":
        # 21 Dec 2026: once both sides have signed, the top Download PDF is the SIGNED copy (it used to hand back the
        # unsigned original, which looked blank next to the emailed signed copy).
        from app.services.signing import SigningServiceError, retrieve_executed_artifact_bytes

        try:
            executed = retrieve_executed_artifact_bytes(overlay.request_id, organization_id)
        except SigningServiceError:
            executed = None
        if executed:
            base = sanitize_change_order_filename(change_order)
            return send_file(
                BytesIO(executed),
                mimetype="application/pdf",
                as_attachment=True,
                download_name=(base[:-4] if base.lower().endswith(".pdf") else base) + "-signed.pdf",
            )
    if overlay.request_id is not None and overlay.request_status in SENT_SIGNING_STATUSES:
        signing_req = db.session.get(SigningRequest, overlay.request_id)
        if signing_req is not None and signing_req.frozen_artifact is not None:
            try:
                frozen_bytes = retrieve_frozen_artifact_bytes(signing_req.frozen_artifact)
            except Exception:
                from flask import current_app

                current_app.logger.error(
                    "Frozen signing artifact verification failed for sent CO %s",
                    change_order.id,
                    exc_info=True,
                )
                abort(500)
            return send_file(
                BytesIO(frozen_bytes),
                mimetype="application/pdf",
                as_attachment=True,
                download_name=sanitize_change_order_filename(change_order),
            )
    pdf_buffer = generate_change_order_pdf(change_order)
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=sanitize_change_order_filename(change_order),
    )


@project_controls_bp.route(
    "/project-controls/change-orders/<int:id>/review-hold",
    methods=["POST"],
)
def change_order_review_hold(id):
    """Put a change order that is emailed to the reviewer on hold (or take it off hold)."""
    from flask_login import current_user
    from app.services.change_order_meta import set_review_hold

    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    held = (request.form.get("held") or "").strip().lower() in ("1", "true", "yes", "on")
    actor = getattr(current_user, "name", None) or getattr(current_user, "email", None) or "Office"
    set_review_hold(change_order, held, actor=str(actor))
    flash(
        "On hold: no reminders to Ben and no red flag until you take it off hold." if held
        else "Off hold: Ben is waited on and reminded every 2 days again.",
        "success",
    )
    return redirect(url_for("project_controls.view_change_order", id=change_order.id))


@project_controls_bp.route("/project-controls/change-orders/<int:id>/approve-and-send", methods=["POST"])
def approve_and_send_change_order(id):
    """Office page: approve the change order and send it to the customer for signature in one step.

    Joel, 19 Dec 2026: if Ben is in the field and asks the office to send it, Ben cannot be a blocker. Same
    safeguards as Ben's review link: customer on file, 'confirm ready' tick, nothing already sent."""
    from flask import session
    from flask_login import current_user
    from app.services.change_order_review import (
        ChangeOrderReviewError,
        approve_and_send_change_order_via_review_link,
    )
    from app.services.work_scope import actor_name
    from app.models.transactional_message import STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED

    change_order = repo.get_change_order(id)
    if change_order is None:
        abort(404)
    organization_id = getattr(g, "organization_id", None) or get_current_organization_id()
    back = redirect(url_for("project_controls.view_change_order", id=change_order.id))
    from app.services.calisign import client_signer_prefill

    prefill = _signer_prefill(change_order, organization_id) or client_signer_prefill(change_order.project) or {}
    signer_name = (request.form.get("signer_name") or prefill.get("name") or "").strip()
    signer_email = (request.form.get("signer_email") or prefill.get("email") or "").strip()
    try:
        expiry_days = int(request.form.get("expiry_days") or 14)
    except (TypeError, ValueError):
        expiry_days = 14
    try:
        issued = approve_and_send_change_order_via_review_link(
            change_order.id,
            organization_id=organization_id,
            reviewer_name=actor_name(current_user),
            reviewer_email=getattr(current_user, "email", "") or "",
            creator_user_id=getattr(current_user, "id", None),
            signer_name=signer_name,
            signer_email=signer_email,
            confirmed_ready=(request.form.get("confirm_ready") or "").strip().lower() in {"1", "yes", "on", "true"},
            expiry_days=expiry_days,
            channel="office page",
        )
    except ChangeOrderReviewError as exc:
        flash(str(exc), "error")
        return back
    session["signing_invitation_request_id"] = issued.request.id
    session["signing_invitation_url"] = request.host_url.rstrip("/") + issued.path
    mail = getattr(issued, "mail_message", None)
    if getattr(mail, "status", None) in {STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED}:
        flash(f"Approved and sent to {signer_name} ({signer_email}) for signature.", "success")
    else:
        flash("Approved. The signing link was created but the email was NOT delivered. "
              "See the Email line below, or copy the link and send it yourself.", "error")
    return back
