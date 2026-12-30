"""V2-095 warranty register, callbacks and the customer handover summary, per job. Office members only.

/projects/<id>/warranty                 the register: add a warranty, log a callback, resolve it, open the handover PDF"""
from __future__ import annotations

import secrets
from datetime import date

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.models.warranty import KIND_LABELS
from app.services import warranty as W
from app.services.transactional_email import TransactionalEmailError
from app.services.organizations import get_current_organization_id
from app.services.service_work_orders import ServiceError

warranty_bp = Blueprint("warranty", __name__, url_prefix="/projects")


def _delivery_label(status):
    return {
        "ACCEPTED": "Accepted for delivery",
        "LOCAL_CAPTURED": "Captured, not sent",
        "SKIPPED_ALLOWLIST": "Sending restricted. Contact the office",
        "FAILED_CONFIG": "Email unavailable. Contact the office",
    }.get(status, "Delivery unconfirmed. Check with the office before resending")


def _org():
    return get_current_organization_id()


def _project_or_404(project_id):
    try:
        return W.project_or_error(_org(), project_id)
    except ServiceError:
        abort(404)


def _day(raw):
    try:
        return date.fromisoformat((raw or "").strip()) if (raw or "").strip() else None
    except ValueError:
        raise ServiceError("Enter the date as year-month-day.")


@warranty_bp.route("/<int:project_id>/warranty")
def register(project_id):
    project = _project_or_404(project_id)
    org = _org()
    ws = W.warranties(org, project.id)
    return render_template("warranty/register.html", project=project, warranties=[(w, W.status_of(w)) for w in ws],
                           callbacks=W.callbacks(org, project.id), kinds=KIND_LABELS, words=W.STATUS_WORDS,
                           delivery_label=_delivery_label, handover=W.handover(org, project.id), handover_deliveries=W.handover_deliveries(project.id), token=secrets.token_urlsafe(12))


def _act(project_id, fn, ok):
    project = _project_or_404(project_id)
    try:
        fn(project)
    except ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash(ok, "success")
    return redirect(url_for("warranty.register", project_id=project.id))


@warranty_bp.route("/<int:project_id>/warranty", methods=["POST"])
def add(project_id):
    f = request.form
    return _act(project_id, lambda p: W.add_warranty(_org(), p.id, user=current_user, kind=f.get("kind"),
                description=f.get("description"), term_months=f.get("term_months"), starts_on=_day(f.get("starts_on")),
                provider=f.get("provider", ""), terms=f.get("terms", ""), submission_token=f.get("submission_token")),
                "Warranty recorded.")


@warranty_bp.route("/<int:project_id>/warranty/callbacks", methods=["POST"])
def callback(project_id):
    f = request.form
    return _act(project_id, lambda p: W.log_callback(_org(), p.id, user=current_user, description=f.get("description"),
                warranty_id=f.get("warranty_id"), reported_on=_day(f.get("reported_on")),
                open_service_call=f.get("open_service_call") == "1", honour_expired=f.get("honour_expired") == "1",
                submission_token=f.get("submission_token")), "Callback logged.")


@warranty_bp.route("/<int:project_id>/warranty/callbacks/<int:callback_id>/resolve", methods=["POST"])
def resolve(project_id, callback_id):
    return _act(project_id, lambda p: W.resolve_callback(_org(), p.id, callback_id, user=current_user,
                resolution=request.form.get("resolution")), "Callback resolved.")


@warranty_bp.route("/<int:project_id>/warranty/handover/send", methods=["POST"])
def handover_send(project_id):
    def go(p):
        m = W.send_handover(_org(), p.id, user=current_user, to=request.form.get("to", ""))
        flash(_delivery_label(m.status) + ".", "success" if m.status == "ACCEPTED" else "warning")
    project = _project_or_404(project_id)
    try:
        go(project)
    except TransactionalEmailError:
        flash("Check the customer’s email address and try again.", "error")
    except ServiceError as exc:
        flash(str(exc), "error")
    return redirect(url_for("warranty.register", project_id=project.id))


@warranty_bp.route("/warranties/expiring")
def expiring():
    org = _org()
    rows = []
    for w in W.expiring(org, within_days=W.SOON_DAYS):
        project = _project_or_404(w.project_id)
        status = W.reminder_status(w)
        rows.append((w, project, _delivery_label(status) if status else "No reminder recorded"))
    return render_template("warranty/expiring.html", rows=rows, days=W.SOON_DAYS)


@warranty_bp.route("/warranties/expiring/remind", methods=["POST"])
def expiring_remind():
    try:
        r = W.send_expiry_reminders(_org(), user=current_user)
    except ServiceError as exc:
        flash(str(exc), "error")
    else:
        summary = []
        if r["sent"]:
            summary.append(f"New reminder records: {len(r['sent'])}. Check delivery below.")
        if r["already"]:
            summary.append(f"Already recorded: {len(r['already'])}. No repeat email.")
        if r["no_email"]:
            summary.append(f"Check the customer email for {len(r['no_email'])} warranties.")
        flash(" ".join(summary) or "No reminders due.", "warning" if r["no_email"] else "info")
    return redirect(url_for("warranty.expiring"))


@warranty_bp.route("/<int:project_id>/warranty/handover.pdf")
def handover_pdf(project_id):
    project = _project_or_404(project_id)
    return Response(W.handover_pdf(_org(), project.id), mimetype="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="warranty-summary.pdf"',
                             "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
