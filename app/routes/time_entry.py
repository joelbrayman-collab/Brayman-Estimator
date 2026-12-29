"""FG-035 TIME office review, approval, and desktop entry.

Same LabourTimeEntry authority as Field Web. No separate desktop engine.
"""

from datetime import date, timedelta
from app.services.local_time import local_today

from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user

from app.models.time_entry import (
    TIME_STATUS_APPROVED,
    TIME_STATUS_RETURNED,
    TIME_STATUS_SUBMITTED,
)
from app.services.organizations import get_current_organization
from app.services.shared_api import list_current_operating_projects, list_organization_projects
from app.services.time_entry import (
    TimeEntryError,
    TimeEntryForbiddenError,
    TimeEntryNotFoundError,
    approve_time,
    contractor_time_status_label,
    correct_approved_time,
    get_time_entry,
    list_time_entries,
    ensure_company_time_project,
    get_company_time_project,
    list_time_work_choices,
    org_time_workers,
    return_time,
    submit_time,
    time_entry_presentation,
)

time_entry_bp = Blueprint("time_entry", __name__, url_prefix="/time")

REVIEW_STATUSES = (
    TIME_STATUS_SUBMITTED,
    TIME_STATUS_RETURNED,
    TIME_STATUS_APPROVED,
)


def _org():
    return get_current_organization()


def _optional_int(value):
    raw = (value or "").strip()
    if not raw:
        return None
    return int(raw)


def _optional_date(value):
    raw = (value or "").strip()
    if not raw:
        return None
    return date.fromisoformat(raw)


@time_entry_bp.route("")
def review():
    organization = _org()
    status = (request.args.get("status") or "").strip() or None
    if status and status not in REVIEW_STATUSES:
        status = None
    try:
        project_id = _optional_int(request.args.get("project_id"))
        worker_id = _optional_int(request.args.get("worker_user_id"))
        date_from = _optional_date(request.args.get("from"))
        date_to = _optional_date(request.args.get("to"))
    except (TypeError, ValueError):
        flash("Check the time filters.", "error")
        return redirect(url_for("time_entry.review"))
    if date_from is None and date_to is None and not request.args:
        date_from = local_today() - timedelta(days=6)
        date_to = local_today()
    entries = list_time_entries(
        organization_id=organization.id,
        project_id=project_id,
        worker_user_id=worker_id,
        status=status,
        work_date_from=date_from,
        work_date_to=date_to,
    )
    rows = [time_entry_presentation(entry) for entry in entries]
    from app.services.quickbooks_time import status_label_for_entry

    for row in rows:
        row["qbt_label"] = status_label_for_entry(row["entry"].id)
    return render_template(
        "time/review.html",
        rows=rows,
        totals=_view_totals(rows),
        company_time_project=get_company_time_project(organization.id),
        qbt_connected=_qbt_connected(),
        projects=list_organization_projects(organization.id),
        workers=org_time_workers(organization.id),
        statuses=REVIEW_STATUSES,
        status_label=contractor_time_status_label,
        filters={
            "status": status or "",
            "project_id": project_id,
            "worker_user_id": worker_id,
            "from": date_from.isoformat() if date_from else "",
            "to": date_to.isoformat() if date_to else "",
        },
    )


def _qbt_connected() -> bool:
    """Whether QuickBooks Time sending is switched on (read-only; the link says "not connected" when it is off)."""
    from app.services.quickbooks_time import connection_status

    return bool(connection_status().get("connected"))


def _view_totals(rows):
    """Hours in this view by status and by kind of work (original, each change order, extra, company)."""
    from decimal import Decimal

    by_status = {}
    by_kind = {}
    for row in rows:
        entry = row["entry"]
        hours = Decimal(str(entry.hours))
        by_status[row["status_label"]] = by_status.get(row["status_label"], Decimal("0")) + hours
        label = row["scope_label"] + (f" · {row['change_order_label']}" if row["change_order_label"] else "")
        by_kind[label] = by_kind.get(label, Decimal("0")) + hours
    return {"by_status": sorted(by_status.items()), "by_kind": sorted(by_kind.items())}


@time_entry_bp.route("/company-time", methods=["POST"])
def setup_company_time():
    """Office: make the one company-time project (shop, yard, equipment, safety meetings). Idempotent."""
    organization = _org()
    existing = get_company_time_project(organization.id)
    project = ensure_company_time_project(
        organization.id,
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    )
    if existing is None:
        flash(
            "Shop / Company Work is ready. Crew choose Shop / Company Work on My time; it is never billed to a customer.",
            "success",
        )
    else:
        flash("Shop / Company Work is already set up.", "success")
    return redirect(url_for("payroll_time.company_work"))


@time_entry_bp.route("/new", methods=["GET", "POST"])
def new_entry():
    organization = _org()
    projects = list_current_operating_projects(organization.id)
    project_id = None
    next_view = (request.args.get("next") or request.form.get("next") or "").strip()
    try:
        project_id = _optional_int(request.args.get("project_id"))
        if project_id is None:
            project_id = _optional_int(request.form.get("project_id"))
    except (TypeError, ValueError):
        flash("Choose a project.", "error")
        return redirect(url_for("time_entry.new_entry"))
    project = None
    choices = []
    bound_from_query = _optional_int(request.args.get("project_id")) is not None
    if project_id is not None:
        project = next((row for row in projects if row.id == project_id), None)
        if project is None:
            flash("Project not found.", "error")
            return redirect(url_for("time_entry.new_entry"))
        choices = list_time_work_choices(project.id, organization_id=organization.id)
    if request.method == "POST":
        try:
            posted_id = int(request.form.get("project_id") or 0)
            if bound_from_query and posted_id != project.id:
                raise TimeEntryError("That work does not belong to this project.")
            entry = submit_time(
                project_id=project.id if bound_from_query else posted_id,
                project_work_activity_id=_optional_int(
                    request.form.get("project_work_activity_id")
                )
                or 0,
                hours=request.form.get("hours"),
                work_date=request.form.get("work_date"),
                worker_note=request.form.get("worker_note"),
                extra_work_description=request.form.get("extra_work_description"),
                extra_work_element_id=_optional_int(
                    request.form.get("extra_work_element_id")
                ),
                extra_work_element_name=request.form.get("extra_work_element_name"),
                organization_id=organization.id,
            )
            flash("Time sent for approval.", "success")
            detail_kwargs = {"time_entry_id": entry.id}
            if next_view == "hub":
                detail_kwargs["next"] = "hub"
            return redirect(url_for("time_entry.detail", **detail_kwargs))
        except (TimeEntryError, TypeError, ValueError) as exc:
            flash(str(exc) if isinstance(exc, TimeEntryError) else "Check the time entry.", "error")
    cancel_url = url_for("time_entry.review")
    if next_view == "hub" and project is not None:
        cancel_url = url_for("projects.view_project", id=project.id) + "#hub-time"
    elif project is not None:
        cancel_url = url_for("time_entry.review", project_id=project.id)
    return render_template(
        "time/form.html",
        projects=projects,
        project=project,
        choices=choices,
        today=local_today().isoformat(),
        lock_project=bound_from_query and project is not None,
        next_view=next_view,
        cancel_url=cancel_url,
    )


@time_entry_bp.route("/<int:time_entry_id>")
def detail(time_entry_id):
    organization = _org()
    try:
        entry = get_time_entry(time_entry_id, organization_id=organization.id)
    except TimeEntryNotFoundError as exc:
        flash(str(exc), "error")
        return redirect(url_for("time_entry.review"))
    next_view = (request.args.get("next") or "").strip()
    back_url = url_for("time_entry.review")
    if next_view == "hub":
        back_url = url_for("projects.view_project", id=entry.project_id) + "#hub-time"
    elif entry.project_id:
        back_url = url_for("time_entry.review", project_id=entry.project_id)
    from app.services import quickbooks_time as qbt

    transfer = qbt.transfer_for_entry(entry.id)
    return render_template(
        "time/detail.html",
        row=time_entry_presentation(entry),
        transfer=transfer,
        transfer_label=qbt.STATUS_LABELS.get(transfer.status) if transfer is not None else None,
        can_review=current_user.id != entry.worker_user_id,
        status_label=contractor_time_status_label,
        next_view=next_view,
        back_url=back_url,
    )


def _send_to_quickbooks_time():
    """Approved hours flow to QuickBooks Time right after approval (only when switched on). A failure never
    undoes the approval; it shows on Company → Time → QuickBooks Time with a Retry."""
    from app.services.quickbooks_time import send_after_approval

    result = send_after_approval(get_current_organization().id, actor=current_user)
    if result and result.get("connected"):
        if result["failed"] or result["needs_setup"]:
            flash("Not everything reached QuickBooks Time. Open QuickBooks Time transfers to fix and retry.", "error")
        elif result["sent"] or result["updated"]:
            flash(f"Sent to QuickBooks Time: {result['sent'] + result['updated']}.", "success")


@time_entry_bp.route("/<int:time_entry_id>/approve", methods=["POST"])
def approve(time_entry_id):
    try:
        approve_time(time_entry_id=time_entry_id, seen_revision=request.form.get("seen_revision", ""))
        flash("Time approved.", "success")
        _send_to_quickbooks_time()
    except (TimeEntryError, TimeEntryForbiddenError, TimeEntryNotFoundError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("time_entry.detail", time_entry_id=time_entry_id))


@time_entry_bp.route("/<int:time_entry_id>/return", methods=["POST"])
def return_entry(time_entry_id):
    try:
        return_time(time_entry_id=time_entry_id, reason=request.form.get("reason") or "",
                    seen_revision=request.form.get("seen_revision", ""))
        flash("Time returned.", "success")
    except (TimeEntryError, TimeEntryForbiddenError, TimeEntryNotFoundError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("time_entry.detail", time_entry_id=time_entry_id))


@time_entry_bp.route("/approve-selected", methods=["POST"])
def approve_selected():
    ids = request.form.getlist("time_entry_id")
    approved = 0
    errors = []
    for raw in ids:
        try:
            approve_time(time_entry_id=int(raw), seen_revision=request.form.get(f"seen_{raw}", ""))
            approved += 1
        except (TimeEntryError, TimeEntryForbiddenError, TimeEntryNotFoundError, ValueError) as exc:
            errors.append(str(exc))
    if approved:
        flash(f"Approved {approved} time {'entry' if approved == 1 else 'entries'}.", "success")
        _send_to_quickbooks_time()
    if errors:
        flash(errors[0], "error")
    return redirect(url_for("time_entry.review", **{k: v for k, v in request.args.items() if v}))


@time_entry_bp.route("/<int:time_entry_id>/correct", methods=["POST"])
def correct(time_entry_id):
    try:
        correction = correct_approved_time(
            time_entry_id=time_entry_id,
            hours=request.form.get("hours"),
            reason=request.form.get("reason") or "",
            work_date=request.form.get("work_date") or None,
            seen_revision=request.form.get("seen_revision", ""),
        )
        flash("Approved time corrected. The original entry is kept.", "success")
        _send_to_quickbooks_time()
        return redirect(url_for("time_entry.detail", time_entry_id=correction.id))
    except (TimeEntryError, TimeEntryForbiddenError, TimeEntryNotFoundError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("time_entry.detail", time_entry_id=time_entry_id))
