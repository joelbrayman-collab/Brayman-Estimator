"""Cost and margin control, actuals and closeout by work package (Joel, 30 Oct 2026). Office only."""

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.models.project import Project
from app.routes.projects import projects_bp
from app.services.organizations import get_current_organization_id


def _project(project_id):
    return Project.query.filter_by(id=project_id, organization_id=get_current_organization_id()).first_or_404()


@projects_bp.route("/<int:id>/package-controls", methods=["GET", "POST"])
def package_controls(id):
    from app.services import package_controls as PC
    from app.services.financial_access import require_project_economics

    require_project_economics()  # FG-042 S2b: cost, price and profit by package. Economics permission only.

    project = _project(id)
    if request.method == "POST":
        actor = (getattr(current_user, "display_name", None) or getattr(current_user, "email", "") or "").strip()
        try:
            PC.record_closeout(project, actor=actor, note=request.form.get("note", ""))
        except ValueError as exc:
            flash(str(exc), "error")
        else:
            flash("Closeout recorded. Its calibration factors are proposals for future estimates; nothing is "
                  "changed automatically.", "success")
        return redirect(url_for("projects.package_controls", id=project.id))
    from app.models.closeout import ProjectCloseoutRecord

    return render_template("projects/package_controls.html", project=project, report=PC.closeout_report(project),
                           closeouts=ProjectCloseoutRecord.query.filter_by(project_id=project.id)
                           .order_by(ProjectCloseoutRecord.id.desc()).all(),
                           calibration=PC.calibration_proposals(project.organization_id))


@projects_bp.route("/<int:id>/completion-forecast", methods=["GET", "POST"])
def completion_forecast(id):
    """Read-only forecast. Never dispatch this form to the closeout handler."""
    from flask import make_response
    from app.services.financial_access import require_project_economics
    from app.services.monitor import assemble_monitor_v1, preview_completion_cost
    from app.services.service_work_orders import ServiceError

    require_project_economics()
    project = _project(id)
    monitor = assemble_monitor_v1(project, project.organization_id)
    actual = monitor.get("with_approved_time") or {}
    result = error = None
    if monitor.get("current_authorized_pre_tax_revenue") is None:
        error = "Check the accepted proposal and lock its estimate before forecasting."
    elif actual.get("state") != "OK" or actual.get("total") is None or actual.get("waiting_hours"):
        error = "Review pending time and missing labour rates before forecasting."
    ready = error is None
    if ready and request.method == "POST":
        try:
            result = preview_completion_cost(monitor, outstanding=request.form.get("outstanding"),
                                             remaining=request.form.get("remaining"))
        except ServiceError:
            error = "Enter both amounts in dollars and cents. Use 0 if none remains."
    response = make_response(render_template("projects/completion_forecast.html", project=project,
                             ready=ready, actual=actual, result=result, error=error))
    response.headers["Cache-Control"] = "private, no-store"
    return response
