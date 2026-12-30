"""Suzanne's Receipts Inbox and the QuickBooks Online connection (25 Oct 2026), on the Accounting blueprint.

Accounting's own rule applies (accounting_bp.before_request: require_office_financial_access): the owner, System
Administrators and office members; a Field-only member never. Connecting or disconnecting QuickBooks is further
limited to the owner or a System Administrator (quickbooks_online.require_connect_authority).

/accounting/receipts                         the inbox, by status and job
/accounting/receipts/<id>                    the original image, review, approve, transfer result, retry, history
/accounting/quickbooks-online                connection status, Connect / Disconnect, the accounting mapping
/accounting/quickbooks/callback              Intuit's OAuth 2.0 redirect (state checked, code exchanged once)
/accounting/quickbooks-online/reconciliation  every confirmed receipt with its QuickBooks transaction and attachment
"""

from __future__ import annotations

import hmac

from flask import abort, flash, redirect, render_template, request, session, url_for
from flask_login import current_user

from app import db
from app.models.field_operations import FieldReceipt, RECEIPT_STATUS_LABELS, RECEIPT_STATUSES
from app.routes.accounting import accounting_bp
from app.services import quickbooks_online as qbo
from app.services import receipts as R
from app.services.field_operations import FieldOperationError
from app.services.organizations import get_current_organization_id


def _org():
    return get_current_organization_id()


def _company_id(org):
    from app.services.time_entry import get_company_time_project

    company = get_company_time_project(org)
    return company.id if company is not None else None


def _receipt_or_404(receipt_id):
    row = R.receipt_for(_org(), receipt_id)
    if row is None:
        abort(404)
    return row


def _inbox_filters():
    status = request.args.get("status") if request.args.get("status") in RECEIPT_STATUSES else None
    project_id = request.args.get("project_id", type=int)
    if project_id is not None and not 0 < project_id < 2**63:
        abort(404)
    return {"status": status, "project_id": project_id}


@accounting_bp.route("/receipts")
def receipts_inbox():
    org = _org()
    filters = _inbox_filters()
    status, project_id = filters["status"], filters["project_id"]
    return render_template("accounting/receipts.html", rows=R.inbox(org, status=status, project_id=project_id),
                           counts=R.counts(org, project_id=project_id), status=status, labels=RECEIPT_STATUS_LABELS,
                           statuses=RECEIPT_STATUSES, project_id=project_id, projects=R.project_choices(org),
                           qbo=qbo.status(org), company_id=_company_id(org))


@accounting_bp.route("/receipts/<int:receipt_id>", methods=["GET", "POST"])
def receipt_detail(receipt_id):
    row = _receipt_or_404(receipt_id)
    org = row.organization_id
    filters = _inbox_filters()
    draft = {}
    stale = False
    if request.method == "POST":
        action = request.form.get("action")
        transfer = row.qbo_transfer
        try:
            if action in ("review", "approve", "flag") and "receipt_version" in request.form:
                # Claim the displayed version until the service commits (including on SQLite).
                expected = request.form.getlist("receipt_version")
                if expected != [row.updated_at.isoformat()] or FieldReceipt.query.filter_by(
                    id=row.id, organization_id=org, updated_at=row.updated_at
                ).update({FieldReceipt.updated_at: FieldReceipt.updated_at}, synchronize_session=False) != 1:
                    stale = True
                    raise FieldOperationError("This receipt changed while you had it open. Nothing was saved. "
                                              "Open the latest receipt to check it before continuing.")
            if action == "review":
                R.review(row, current_user, request.form)
                flash("Review saved. Approve it for QuickBooks when it is right.", "success")
            elif action == "flag":
                R.flag(row, current_user, request.form.get("reason", ""))
                flash("Marked Needs Attention.", "success")
            elif action == "approve":
                # Approval acts on saved values. Never silently discard edits in the shared form.
                saved = {
                    "vendor_name": row.vendor_name or row.entered_supplier or "",
                    "receipt_date": row.receipt_date.isoformat() if row.receipt_date else "",
                    "project_id": str(row.project_id),
                    "purchase_order_id": str(row.purchase_order_id or ""),
                    "existing_qbo_txn_type": row.existing_qbo_txn_type or "",
                    "existing_qbo_txn_id": str(row.existing_qbo_txn_id or ""),
                }
                for key in ("subtotal", "tax_amount", "total"):
                    value = getattr(row, key)
                    if key == "total" and value is None:
                        value = row.entered_amount
                    saved[key] = "%.2f" % value if value is not None else ""
                if any(key in request.form and request.form.getlist(key) != [value]
                       for key, value in saved.items()):
                    action = "unsaved"
                    raise FieldOperationError(
                        "This differs from the saved receipt. Nothing was approved. "
                        "Check the details and select Save review before approving."
                    )
                result = R.approve(row, current_user)
                flash(result["message"] or "Approved for QuickBooks.", "success")
            elif action == "retry" and transfer is not None:
                qbo.retry(transfer, current_user)
                flash(qbo.outcome_message(row) or "Retried.", "success")
            elif action == "choose" and transfer is not None:
                qbo.choose_candidate(transfer, current_user, txn_type=request.form.get("txn_type", ""),
                                     txn_id=request.form.get("txn_id", ""))
                flash(qbo.outcome_message(row), "success")
            elif action == "create_anyway" and transfer is not None:
                qbo.create_anyway(transfer, current_user, request.form.get("reason", ""))
                flash(qbo.outcome_message(row), "success")
            elif action == "link_vendor":
                qbo.link_vendor(org, current_user, row.vendor_name or "", request.form.get("qbo_name", ""))
                flash("QuickBooks vendor linked. Press Retry to send.", "success")
            elif action == "link_customer":
                qbo.link_customer(org, current_user, row.project, request.form.get("qbo_name", ""))
                flash("QuickBooks customer linked. Press Retry to send.", "success")
            else:
                abort(400)
        except (FieldOperationError, qbo.QuickBooksOnlineError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
            if action == "flag" and stale:
                draft = {"reason": request.form.get("reason", "")[:2000]}
            if (action in ("review", "unsaved") or (stale and action == "approve")) and row.status in ("NEW", "NEEDS_ATTENTION", "REVIEWED", "SYNC_FAILED"):
                draft = {key: request.form[key] for key in (
                    "vendor_name", "receipt_date", "subtotal", "tax_amount", "total",
                    "existing_qbo_txn_type", "existing_qbo_txn_id", "project_id", "purchase_order_id",
                ) if key in request.form}
        if not draft:
            return redirect(url_for("accounting.receipt_detail", receipt_id=row.id, **filters))
    db.session.refresh(row)
    projects = R.project_choices(org)
    orders = R.purchase_order_choices(row)
    # Unknown selections must not silently switch to the first job on correction.
    if draft.get("project_id") not in {str(project.id) for project in projects}:
        if "project_id" in draft:
            draft["project_id"] = str(row.project_id)
    if draft.get("purchase_order_id") and draft["purchase_order_id"] not in {str(order.id) for order in orders}:
        draft["purchase_order_id"] = str(row.purchase_order_id or "")
    return render_template("accounting/receipt.html", inbox_filters=filters, draft=draft, stale=stale, receipt=row, transfer=row.qbo_transfer,
                           projects=projects, orders=orders,
                           company_id=_company_id(org),
                           history=R.history(row), qbo_events=qbo.events(org, receipt_id=row.id),
                           qbo=qbo.status(org), blockers=R.approval_blockers(row),
                           outcome=qbo.outcome_message(row))


@accounting_bp.route("/quickbooks-online", methods=["GET", "POST"])
def quickbooks_online():
    org = _org()
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "mapping":
                qbo.save_mapping(org, current_user, request.form)
                flash("QuickBooks accounts saved.", "success")
            elif action == "send_waiting":
                summary = qbo.send_waiting(org, actor=current_user)
                flash(f"Sent {summary['tried']}: {summary['confirmed']} confirmed, {summary['review']} need review, "
                      f"{summary['failed']} failed, {summary['waiting']} still waiting.", "success")
            elif action == "disconnect":
                qbo.disconnect(org, current_user)
                flash("Disconnected from QuickBooks Online.", "success")
            else:
                abort(400)
        except qbo.QuickBooksOnlineError as exc:
            db.session.rollback()
            flash(str(exc), "error")
        return redirect(url_for("accounting.quickbooks_online"))
    from app.services.instance_authority import is_instance_owner, is_system_administrator

    return render_template("accounting/quickbooks_online.html", qbo=qbo.status(org), lists=qbo.lists(org),
                           counts=qbo.transfer_counts(org), events=qbo.events(org, limit=40),
                           can_connect=is_instance_owner(current_user, org) or is_system_administrator(current_user, org),
                           payment_types=("Cash", "Check", "CreditCard"))


@accounting_bp.route("/quickbooks-online/connect", methods=["POST"])
def quickbooks_online_connect():
    org = _org()
    try:
        url, state = qbo.authorization_url(org, current_user)
    except qbo.QuickBooksOnlineError as exc:
        flash(str(exc), "error")
        return redirect(url_for("accounting.quickbooks_online"))
    session[qbo.STATE_SESSION_KEY] = {"digest": qbo.state_digest(state), "org": org}
    return redirect(url)


@accounting_bp.route("/quickbooks/callback")
def quickbooks_callback():
    """Intuit sends the person back here with ?code&realmId&state (or ?error). One use; the state must match."""
    org = _org()
    expected = session.pop(qbo.STATE_SESSION_KEY, None) or {}
    state = request.args.get("state", "")
    if not expected or expected.get("org") != org or not hmac.compare_digest(expected.get("digest", ""),
                                                                            qbo.state_digest(state)):
        flash("This QuickBooks sign-in expired or was not started here. Start again from Connection below.",
              "error")
        return redirect(url_for("accounting.quickbooks_online"))
    if request.args.get("error"):
        flash("QuickBooks access wasn’t approved. To try again, use Connection below.", "error")
        return redirect(url_for("accounting.quickbooks_online"))
    try:
        qbo.complete_authorization(org, current_user, code=request.args.get("code", ""),
                                          realm_id=request.args.get("realmId", ""))
        flash("QuickBooks connected. Choose the accounts below.",
              "success")
    except qbo.QuickBooksOnlineError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:  # never show a token or a stack in the page
        db.session.rollback()
        from flask import current_app
        current_app.logger.error("QuickBooks sign-in failed. Check connection status before retry.")
        flash("We couldn’t confirm the connection. Check its status below before trying again.", "error")
    return redirect(url_for("accounting.quickbooks_online"))


@accounting_bp.route("/quickbooks-online/reconciliation")
def quickbooks_online_reconciliation():
    org = _org()
    return render_template("accounting/qbo_reconciliation.html", rows=qbo.reconciliation(org))


@accounting_bp.route("/quickbooks-online/projects", methods=["GET", "POST"])
def quickbooks_projects():
    """Projects in QuickBooks Online and QuickBooks Time: status, matches to confirm (once), retry, history."""
    from app.models.field_operations import AccountingProjectLink
    from app.services import accounting_project_sync as P

    org = _org()
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "sync_all":
                summary = P.sync_all(org, actor=current_user)
                if summary.get("off"):
                    raise P.ProjectSyncError("Project sync is not switched on. Ask your administrator to arrange setup.")
                flash(f"Checked {summary['projects']} projects: {summary['synced']} in step, {summary['confirm']} to "
                      f"confirm, {summary['failed']} failed, {summary['waiting']} waiting.", "success")
            else:
                link = db.session.get(AccountingProjectLink, request.form.get("link_id", type=int) or 0)
                if link is None or link.organization_id != org:
                    abort(404)
                if action == "confirm":
                    P.confirm_match(link, current_user, system=request.form.get("system", ""),
                                    record_id=request.form.get("record_id", ""))
                    flash("Match confirmed. It is used from now on; nothing new was made in QuickBooks.", "success")
                elif action == "retry":
                    P.retry(link, current_user)
                    flash("Retried.", "success")
                else:
                    abort(400)
        except (P.ProjectSyncError, qbo.QuickBooksOnlineError) as exc:
            db.session.rollback()
            flash(str(exc), "error")
        return redirect(url_for("accounting.quickbooks_projects"))
    return render_template("accounting/qbo_projects.html", rows=P.rows(org), enabled=P.enabled(), qbo=qbo.status(org))
