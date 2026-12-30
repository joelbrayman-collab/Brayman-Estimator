"""Accounting pages: invoices, QuickBooks files, reconciliation (Joel, 21 Oct 2026).

/accounting                         overview: QuickBooks status, exports, last reconciliation, history
/accounting/invoices                every invoice; /accounting/projects/<id>/invoices/new makes one
/accounting/invoices/<id>           one invoice (void, record a correction)
/accounting/export/<kind>           preview (GET) and download (POST) a QuickBooks file
/accounting/reconcile               upload QuickBooks' Invoice List CSV
/accounting/reconcile/time          upload QuickBooks' time report CSV (approved hours by worker and day)

Office members only: a field-only member is refused (403) here as well as by the Field wall.
"""

from __future__ import annotations

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app import db
from app.models import Project
from app.models.accounting import INVOICE_KIND_LABELS, CustomerInvoice
from app.services import accounting as svc
from app.services import quickbooks_online_connector as qbo
from app.services.access_domains import require_office_financial_access
from app.services.organizations import get_current_organization_id

accounting_bp = Blueprint("accounting", __name__, url_prefix="/accounting")

EXPORTS = {
    "customers": ("Customers", "Settings → Import data → Customers"),
    "suppliers": ("Suppliers (vendors)", "Settings → Import data → Suppliers"),
    "invoices": ("Invoices", "Settings → Import data → Invoices"),
    "bills": ("Bills from purchase orders", "Settings → Import data → Bills (check each against the supplier's invoice first)"),
    "purchase_orders": ("Purchase orders (list to enter by hand)", "QuickBooks has no purchase-order import: + New → Purchase order"),
    "time": ("Approved time (hours to enter by hand)",
             "QuickBooks has no time import: + New → Weekly timesheet for each employee, or give the file to whoever runs payroll"),
}


@accounting_bp.before_request
def _office_only():
    return require_office_financial_access()


def _org():
    return get_current_organization_id()


def _invoice_or_404(invoice_id):
    inv = db.session.get(CustomerInvoice, invoice_id)
    if inv is None or inv.organization_id != _org():
        abort(404)
    return inv


@accounting_bp.route("")
def index():
    org = _org()
    counts = {k: (lambda p: (len(p["fresh"]), len(p["again"])))(svc.preview(org, k)) for k in EXPORTS}
    return render_template("accounting/index.html", qbo=qbo.status(), exports=EXPORTS, counts=counts,
                           last=svc.last_reconciliation(org), events=svc.history(org, 30),
                           invoices=svc.invoices(org)[:10])


@accounting_bp.route("/invoices")
def invoices():
    from app.services import customer_payments as cps
    return render_template("accounting/invoices.html", invoices=svc.invoices(_org()), aging=cps.aging(_org()),
                           aging_labels=cps.AGING_BUCKETS)


@accounting_bp.route("/projects/<int:project_id>/invoices/new", methods=["GET", "POST"])
def new_invoice(project_id):
    org = _org()
    project = db.session.get(Project, project_id)
    if project is None or project.organization_id != org:
        abort(404)
    if request.method == "POST":
        form = request.form
        try:
            for key in ("proposal_id", "change_order_id"):
                source = form.get(key)
                if source and not (source.isascii() and source.isdigit() and len(source) <= 19):
                    raise svc.AccountingError("Choose an accepted proposal or approved change order on this project.")
            inv = svc.create_invoice(org, project, user=current_user,
                                     proposal_id=form.get("proposal_id") or None,
                                     change_order_id=form.get("change_order_id") or None,
                                     kind=form.get("kind") or None, amount=form.get("amount") or None,
                                     percent=form.get("percent") or None, description=form.get("description", ""),
                                     basis=form.get("invoice_basis"),
                                     change_order_seen=(form.get(f"seen_co_{form.get('change_order_id')}", "-")
                                                        if form.get("change_order_id") else None))
        except svc.AccountingError as exc:
            flash(str(exc), "error")
        else:
            if getattr(inv, "replayed", False):
                flash(f"Invoice {inv.number} was already made a moment ago. Nothing was billed twice.", "success")
            else:
                flash(f"Invoice {inv.number} made: ${inv.total:,.2f} with HST. Export it on the Accounting page.", "success")
            return redirect(url_for("accounting.invoice", invoice_id=inv.id))
    approved = svc.approved_change_orders(org, project.id)
    proposals = list(svc.accepted_proposals(org, project.id))
    basis = svc.invoice_form_basis(org, project.id)
    draft = {}
    if (request.method == "POST" and form.get("invoice_basis") == basis
            and not form.get("change_order_id")
            and any(str(p.id) == form.get("proposal_id") for p in proposals)
            and form.get("kind") in INVOICE_KIND_LABELS and form.get("kind") != "CHANGE_ORDER"):
        draft = {key: form.get(key, "") for key in ("proposal_id", "kind", "amount", "percent", "description")}
    return render_template("accounting/new_invoice.html", project=project, kinds=INVOICE_KIND_LABELS,
                           proposals=proposals, draft=draft,
                           change_orders=[c for c in approved if svc._change_order_amounts(c)[0] > 0],
                           over_billed=svc.billed_over_contract(org, project.id),
                           credit_orders=[c for c in approved if svc._change_order_amounts(c)[0] <= 0],
                           existing=svc.invoices(org, project.id), invoice_basis=basis,
                           co_basis={c.id: svc.change_order_invoice_basis(c) for c in approved})


@accounting_bp.route("/invoices/<int:invoice_id>")
def invoice(invoice_id, *, payment_error=None):
    inv = _invoice_or_404(invoice_id)
    from uuid import uuid4
    events = svc.invoice_history(_org(), inv.number)
    from app.models.customer_payment import PAYMENT_METHOD_LABELS
    from app.services import customer_payments as cps
    org = _org()
    payments = cps.payments_for(org, inv)
    newest = max([p.id for p in payments] or [0])
    paid = f"{inv.amount_paid:.2f}"
    draft = {}
    if payment_error:
        # Never carry a stale payment onto a changed ledger or reselect duplicate confirmation.
        if (request.form.get("after_payment_id") != str(newest)
                or request.form.get("paid_basis") != paid
                or inv.status not in ("SENT", "PARTLY_PAID") or inv.balance_due <= 0):
            flash(payment_error, "error")
            return redirect(url_for("accounting.invoice", invoice_id=inv.id))
        draft = {key: request.form.get(key, "") for key in ("amount", "method", "received_on", "reference")}
    return render_template("accounting/invoice.html", invoice=inv, payment_draft=draft, payment_error=payment_error, correction_token=uuid4().hex, events=events, job=svc.job_reference(inv.project),
                           payments=payments, last_payment_id=newest, paid_basis=paid,
                           methods=PAYMENT_METHOD_LABELS,
                           holdback=cps.holdback_amount(org, inv), due_now=cps.due_now(org, inv),
                           base_holdback=cps.base_holdback(org, inv), released=cps.holdback_released(org, inv),
                           release_event=cps.release_event(org, inv))


def _schedule_version(org, project, proposal, contract, tax, rows):
    """Bind both schedule forms to the terms displayed, even if SQLite reuses a step ID."""
    import hashlib
    import json

    steps = [(m.id, m.position, m.label, m.basis, str(m.value), str(m.holdback_percent),
              m.state, m.invoice_id, m.created_at.isoformat()) for m in rows]
    terms = [org, project.id, proposal.id, str(contract), str(tax), steps]
    return hashlib.sha256(json.dumps(terms).encode("utf-8")).hexdigest()


@accounting_bp.route("/projects/<int:project_id>/schedule/<int:proposal_id>", methods=["GET", "POST"])
def payment_schedule(project_id, proposal_id):
    from app.services import customer_payments as cps
    org = _org()
    if request.method == "POST":
        # Read the current terms under the same company claim as the subsequent write.
        from app.services.company_claim import claim_company
        claim_company(org)
    project = db.session.get(Project, project_id)
    if project is None or project.organization_id != org:
        abort(404)
    proposal = next((p for p in svc.accepted_proposals(org, project.id) if p.id == proposal_id), None)
    if proposal is None:
        abort(404)
    contract, tax = svc.proposal_contract_after_credits(org, project.id, proposal)
    rows = cps.milestones(org, proposal.id)
    cancelled = cps.cancelled_steps(org, rows)
    version = _schedule_version(org, project, proposal, contract, tax, rows) + ":" + ",".join(map(str, sorted(cancelled)))
    draft = {}
    if request.method == "POST":
        action = request.form.get("action", "plan")
        try:
            if request.form.get("schedule_version") != version:
                raise svc.AccountingError("The schedule has changed. Review the current steps and try again.")
            if action == "invoice":
                if not any(str(m.id) == request.form.get("milestone_id") for m in rows):
                    raise svc.AccountingError("Choose a step on this schedule.")
                inv = cps.invoice_milestone(org, project, request.form.get("milestone_id"), user=current_user)
                flash(f"Invoice {inv.number} made for that step.", "success")
                return redirect(url_for("accounting.invoice", invoice_id=inv.id))
            steps = []
            labels = request.form.getlist("label")
            for i, label in enumerate(labels):
                value = (request.form.getlist("value")[i] if i < len(request.form.getlist("value")) else "").strip()
                if not label.strip() and not value:
                    continue  # an empty row is just unused space
                steps.append({"label": label, "basis": request.form.getlist("basis")[i],
                              "value": value, "holdback_percent": (request.form.getlist("holdback_percent")[i] or "0")})
            cps.plan_schedule(org, project, proposal.id, steps, user=current_user)
            flash("Payment schedule saved.", "success")
        except (svc.AccountingError, IndexError) as exc:
            flash(str(exc) if isinstance(exc, svc.AccountingError) else "Check each step has a name, an amount and a type.", "error")
            # Only redisplay this request's editable plan. Never carry stale terms or invoice actions forward.
            if action == "plan" and request.form.get("schedule_version") == version:
                draft = {key: request.form.getlist(key)[:6] for key in ("label", "basis", "value", "holdback_percent")}
        if not draft:
            return redirect(url_for("accounting.payment_schedule", project_id=project.id, proposal_id=proposal.id))
    planned = sum(((contract * m.value / 100) if m.basis == "PERCENT" else m.value for m in rows if m.id not in cancelled), 0)
    return render_template("accounting/payment_schedule.html", project=project, proposal=proposal, contract=contract,
                           rows=rows, draft=draft, planned=planned, cancelled=cancelled, schedule_version=version, job=svc.job_reference(project))


@accounting_bp.route("/invoices/<int:invoice_id>/payments", methods=["POST"])
def record_payment(invoice_id):
    from datetime import date as _date
    from app.services import customer_payments as cps
    inv = _invoice_or_404(invoice_id)
    try:
        raw = (request.form.get("received_on") or "").strip()
        try:
            day = _date.fromisoformat(raw) if raw else None
        except ValueError:
            raise svc.AccountingError("Enter the date as year-month-day.")
        pay = cps.record_payment(_org(), inv.id, user=current_user, amount=request.form.get("amount", ""),
                                 method=request.form.get("method", ""), received_on=day,
                                 reference=request.form.get("reference", ""), note=request.form.get("note", ""),
                                 confirm_duplicate=request.form.get("confirm_duplicate") == "1",
                                 after_payment_id=request.form.get("after_payment_id"),
                                 paid_basis=request.form.get("paid_basis"))
        if getattr(pay, "replayed", False) and pay.is_reversed:
            raise svc.AccountingError("That payment was already entered and has since been reversed. Nothing new was "
                                      "recorded. To record it again, reload the page and enter it as a new payment.")
    except svc.AccountingError as exc:
        return invoice(invoice_id, payment_error=str(exc))
    else:
        flash("Payment recorded.", "success")
    return redirect(url_for("accounting.invoice", invoice_id=inv.id))


@accounting_bp.route("/invoices/<int:invoice_id>/holdback/<action>", methods=["POST"])
def holdback(invoice_id, action):
    """V2-085: the Office releases a held amount on purpose (or undoes a release made by mistake). Nothing releases by itself."""
    from app.services import customer_payments as cps
    inv = _invoice_or_404(invoice_id)
    if action not in ("release", "undo"):
        abort(404)
    try:
        if action == "release":
            out = cps.release_holdback(_org(), inv.id, user=current_user, expect_held=request.form.get("expect_held"),
                                      expect_event=request.form.get("expect_event", ""),
                                       expect_paid=request.form.get("expect_paid"), note=request.form.get("note", ""))
        else:
            cps.undo_holdback_release(_org(), inv.id, user=current_user, reason=request.form.get("reason", ""),
                                      expect_event=request.form.get("expect_event", ""),
                                      expect_paid=request.form.get("expect_paid", ""))
    except svc.AccountingError as exc:
        flash(str(exc), "error")
    else:
        flash("The holdback was already released. Nothing more was done." if action == "release" and out["replayed"] else
              ("Holdback released. It is now due." if action == "release" else "Release undone. The amount is held again."), "success")
    return redirect(url_for("accounting.invoice", invoice_id=inv.id))


@accounting_bp.route("/payments/<int:payment_id>/reverse", methods=["POST"])
def reverse_payment(payment_id):
    from app.models.customer_payment import CustomerPayment
    from app.services import customer_payments as cps
    pay = db.session.get(CustomerPayment, payment_id)
    if pay is None or pay.organization_id != _org():
        abort(404)
    try:
        cps.reverse_payment(_org(), pay.id, user=current_user, reason=request.form.get("reason", ""))
    except svc.AccountingError as exc:
        flash(str(exc), "error")
    else:
        flash("Payment reversed. The original stays in the history.", "success")
    return redirect(url_for("accounting.invoice", invoice_id=pay.invoice_id))


def _displayed_recipient():
    # Legacy forms without contact fields represent the customer on file.
    return request.form.get("shown_name", ""), request.form.get("shown_email", "")


@accounting_bp.route("/invoices/<int:invoice_id>/bill-to", methods=["POST"])
def bill_to(invoice_id):
    from app.services import customer_payments as cps
    inv = _invoice_or_404(invoice_id)
    try:
        cps.set_bill_to(_org(), inv, user=current_user, expected_recipient=_displayed_recipient(), contact_id=request.form.get("contact_id"))
    except svc.AccountingError as exc:
        flash(str(exc), "error")
    else:
        flash("Billed to " + (inv.billed_to_name or "the customer on file") + ".", "success")
    return redirect(url_for("accounting.invoice", invoice_id=inv.id))


@accounting_bp.route("/invoices/<int:invoice_id>/sent", methods=["POST"])
def mark_sent(invoice_id):
    from app.services import customer_payments as cps
    inv = _invoice_or_404(invoice_id)
    try:
        cps.mark_sent(_org(), inv, user=current_user, expected_recipient=_displayed_recipient())
    except svc.AccountingError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Invoice {inv.number} marked as sent. You can now record payments against it.", "success")
    return redirect(url_for("accounting.invoice", invoice_id=inv.id))


@accounting_bp.route("/invoices/<int:invoice_id>/void", methods=["POST"])
def void(invoice_id):
    inv = _invoice_or_404(invoice_id)
    try:
        svc.void_invoice(_org(), inv, user=current_user, reason=request.form.get("reason", ""))
    except svc.AccountingError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Invoice {inv.number} is void. If it is already in QuickBooks, void it there too.", "success")
    return redirect(url_for("accounting.invoice", invoice_id=inv.id))


@accounting_bp.route("/invoices/<int:invoice_id>/correction", methods=["POST"])
def correction(invoice_id):
    inv = _invoice_or_404(invoice_id)
    try:
        recorded = svc.record_correction(_org(), inv, user=current_user, note=request.form.get("note", ""),
                                         token=request.form.get("form_token"))
    except svc.AccountingError as exc:
        flash(str(exc), "error")
    else:
        flash("Correction recorded in the history." if recorded else "That correction was already recorded. Nothing was added twice.", "success")
    return redirect(url_for("accounting.invoice", invoice_id=inv.id))


@accounting_bp.route("/export/<kind>", methods=["GET", "POST"])
def export(kind):
    if kind not in EXPORTS:
        abort(404)
    org = _org()
    include = request.values.get("include_exported") == "1"
    if request.method == "POST":
        try:
            filename, content, _ = svc.export(org, kind, user=current_user, include_exported=include,
                                              reason=request.form.get("reason", ""))
        except svc.AccountingError as exc:
            flash(str(exc), "error")
            return redirect(url_for("accounting.export", kind=kind, include_exported=1 if include else None))
        return Response(content, mimetype="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    return render_template("accounting/export.html", kind=kind, label=EXPORTS[kind], include=include,
                           preview=svc.preview(org, kind, include_exported=include))


@accounting_bp.route("/reconcile", methods=["GET", "POST"])
def reconcile():
    result = None
    if request.method == "POST":
        upload = request.files.get("report")
        try:
            if upload is None or not upload.filename:
                raise svc.AccountingError("Choose the CSV you exported from QuickBooks.")
            if not upload.filename.lower().endswith(".csv"):
                raise svc.AccountingError("Choose a .csv file (QuickBooks: Export to CSV).")
            result = svc.reconcile(_org(), filename=upload.filename, content=upload.read(svc.MAX_REPORT_BYTES + 1),
                                   user=current_user)
        except svc.AccountingError as exc:
            flash(str(exc), "error")
    return render_template("accounting/reconcile.html", result=result)


@accounting_bp.route("/reconcile/time", methods=["GET", "POST"])
def reconcile_time():
    result = None
    if request.method == "POST":
        upload = request.files.get("report")
        try:
            if upload is None or not upload.filename:
                raise svc.AccountingError("Choose the CSV you exported from QuickBooks.")
            if not upload.filename.lower().endswith(".csv"):
                raise svc.AccountingError("Choose a .csv file (QuickBooks: Export to CSV).")
            result = svc.reconcile_time(_org(), filename=upload.filename,
                                        content=upload.read(svc.MAX_REPORT_BYTES + 1), user=current_user)
        except svc.AccountingError as exc:
            flash(str(exc), "error")
    return render_template("accounting/reconcile_time.html", result=result,
                           last=svc.last_time_reconciliation(_org()))


# Receipts Inbox and the QuickBooks Online connection (Magnificent Seven, 25 Oct 2026), same office rule as above.
from app.routes import receipts_office  # noqa: E402,F401
