"""Office side of the Supplier Hub (Joel, 17 Oct 2026).

Brayman manages supplier accounts and their sign-ins, sends one request to one
supplier, sends concrete as its own request, and places orders on returned quotes.
"""

from __future__ import annotations

from datetime import date
from app.services.local_time import local_today

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app import db
from app.models import Project
from app.models.supplier_catalogue import ContractorSupplierAccount, Supplier, SupplierLocation
from app.models.supplier_portal import (
    CONCRETE_PLACEMENT,
    KIND_CONCRETE,
    ConcreteRequest,
    SupplierRequestShare,
    SupplierUserMembership,
)
from app.services.organizations import get_current_organization_id
from app.services.supplier_signing import signature_from_form, signing_template_helpers
from app.services.supplier_hub import (
    SupplierHubError,
    add_supplier_user,
    create_concrete_request,
    order_lines,
    place_order,
    purchase_order_for,
    revoke_supplier_user,
    send_concrete_request,
    send_material_request,
    share_events,
    supplier_has_sign_in,
    withdraw_share,
    _date,
    save_supplier_brand,
    supplier_brand,
    LOGO_MAX_BYTES,
)

supplier_office_bp = Blueprint("supplier_office", __name__)


def _project(project_id):
    org_id = get_current_organization_id()
    return Project.query.filter_by(id=project_id, organization_id=org_id).first_or_404(), org_id


def _accounts(org_id):
    return (ContractorSupplierAccount.query.filter_by(organization_id=org_id)
            .join(Supplier, Supplier.id == ContractorSupplierAccount.supplier_id)
            .order_by(Supplier.legal_name.asc()).all())


def _actor():
    return ((getattr(current_user, "display_name", None) or getattr(current_user, "email", "")) or "Office").strip()


# ------------------------------------------------------------------ supplier accounts and sign-ins

@supplier_office_bp.route("/suppliers")
def suppliers(one_time_link=None, *, brand_retry=None, brand_error=None):
    org_id = get_current_organization_id()
    accounts = _accounts(org_id)
    members = {}
    for account in accounts:
        members[account.supplier_id] = (SupplierUserMembership.query.filter_by(supplier_id=account.supplier_id)
                                        .order_by(SupplierUserMembership.id.asc()).all())
    brands = {account.supplier_id: supplier_brand(account.supplier_id) for account in accounts}
    from app.services.supplier_hub import readable_text_color

    brand_text = {sid: readable_text_color(b.primary_color if b else None) for sid, b in brands.items()}
    from app.services.supplier_hub import platform_suppliers_to_add

    return render_template("suppliers/index.html", accounts=accounts, members=members, brands=brands,
                           brand_text=brand_text, platform_suppliers=platform_suppliers_to_add(org_id),
                           one_time_link=one_time_link, brand_retry=brand_retry, brand_error=brand_error)


@supplier_office_bp.route("/suppliers", methods=["POST"])
def create_supplier_account():
    from app.services.supplier_catalogue import (
        create_contractor_supplier_account,
        create_supplier,
        create_supplier_location,
    )

    org_id = get_current_organization_id()
    picked = (request.form.get("supplier_id") or "").strip()
    if picked:
        return _add_platform_supplier(org_id, picked)
    name = (request.form.get("legal_name") or "").strip()
    location_name = (request.form.get("location_name") or "").strip() or name
    if not name:
        flash("Choose a supplier already on CalibraytAI, or enter a new supplier's name.", "error")
        return redirect(url_for("supplier_office.suppliers"))
    code = "".join(ch if ch.isalnum() else "-" for ch in name.upper()).strip("-")[:60] or "SUPPLIER"
    try:
        supplier = Supplier.query.filter_by(code=code).first() or create_supplier(code=code, legal_name=name)
        location = (SupplierLocation.query.filter_by(supplier_id=supplier.id).first()
                    or create_supplier_location(supplier_id=supplier.id, code="MAIN", display_name=location_name))
        if ContractorSupplierAccount.query.filter_by(organization_id=org_id, supplier_id=supplier.id).first() is None:
            create_contractor_supplier_account(organization_id=org_id, supplier_id=supplier.id,
                                               supplier_location_id=location.id)
    except Exception as exc:  # the catalogue services raise their own errors with readable messages
        db.session.rollback()
        flash(str(exc) or "The supplier could not be added.", "error")
        return redirect(url_for("supplier_office.suppliers"))
    flash(f"{name} added. Add the store people who will sign in.", "success")
    return redirect(url_for("supplier_office.suppliers"))


def _add_platform_supplier(org_id, picked):
    """Add a supplier chosen from the platform list. Only an id offered by that list is accepted; any
    other id gets the same answer whether or not such a supplier exists (nothing to probe)."""
    from app.services.supplier_catalogue import create_contractor_supplier_account, create_supplier_location
    from app.services.supplier_hub import platform_suppliers_to_add

    offered = dict(platform_suppliers_to_add(org_id))
    try:
        supplier_id = int(picked)
    except ValueError:
        supplier_id = None
    if supplier_id not in offered:
        flash("Choose a supplier from the list, or enter a new supplier's name.", "error")
        return redirect(url_for("supplier_office.suppliers"))
    supplier = db.session.get(Supplier, supplier_id)
    try:
        location = (SupplierLocation.query.filter_by(supplier_id=supplier.id).order_by(SupplierLocation.id.asc()).first()
                    or create_supplier_location(supplier_id=supplier.id, code="MAIN", display_name=supplier.legal_name))
        create_contractor_supplier_account(organization_id=org_id, supplier_id=supplier.id,
                                           supplier_location_id=location.id)
    except Exception as exc:  # the catalogue services raise their own errors with readable messages
        db.session.rollback()
        flash(str(exc) or "The supplier could not be added.", "error")
        return redirect(url_for("supplier_office.suppliers"))
    flash(f"{supplier.legal_name} added. It is already on CalibraytAI with its own store sign-in.", "success")
    return redirect(url_for("supplier_office.suppliers"))


@supplier_office_bp.route("/suppliers/<int:supplier_id>/users", methods=["POST"])
def add_user(supplier_id):
    org_id = get_current_organization_id()
    if ContractorSupplierAccount.query.filter_by(organization_id=org_id, supplier_id=supplier_id).first() is None:
        abort(404)
    supplier = db.session.get(Supplier, supplier_id)
    try:
        user, created = add_supplier_user(organization_id=org_id, supplier=supplier,
                                          display_name=request.form.get("display_name", ""),
                                          email=request.form.get("email", ""), actor_name=_actor())
    except SupplierHubError as exc:
        flash(str(exc), "error")
        return redirect(url_for("supplier_office.suppliers"))
    if not created:
        flash(f"{user.display_name} now also has access to {supplier.legal_name}.", "success")
        return redirect(url_for("supplier_office.suppliers"))
    flash(f"{user.display_name} can now sign in to the Supplier Hub once they choose a password.", "success")
    return _after_link(user, supplier_id)


@supplier_office_bp.route("/suppliers/memberships/<int:membership_id>/send-link", methods=["POST"])
def send_user_link(membership_id):
    """A new sign-in link for supplier staff who cannot sign in (21 Oct 2026): the same one-use,
    expiring set-password link as forgot-password, sent by the contractor who gave the sign-in."""
    org_id = get_current_organization_id()
    membership = db.session.get(SupplierUserMembership, membership_id)
    if membership is None or ContractorSupplierAccount.query.filter_by(
            organization_id=org_id, supplier_id=membership.supplier_id).first() is None:
        abort(404)
    if membership.status != "ACTIVE":
        flash("This sign-in was removed. Give the person Supplier Hub sign-in again first.", "error")
        return redirect(url_for("supplier_office.suppliers"))
    return _after_link(membership.user, membership.supplier_id)


def _after_link(user, supplier_id):
    """Send the set-password link and show the one-time link on this one response only (never flashed, stored
    or logged), emailed or not, as People & Access does (defect 9; sign-in reliability, 26 Oct 2026)."""
    from datetime import datetime

    from app.services.password_reset import BLOCK_RATE_LIMITED, PasswordResetServiceError, send_set_password_link
    from app.services.transactional_email import link_base_url

    try:
        outcome = send_set_password_link(user, client_ip=request.remote_addr)
    except PasswordResetServiceError as exc:
        flash(f"Several links were already sent to {user.email} in the last hour. Try again later."
              if exc.code == BLOCK_RATE_LIMITED else "This sign-in is deactivated.", "error")
        return redirect(url_for("supplier_office.suppliers"))
    minutes = max(1, round((outcome.expires_at - datetime.utcnow()).total_seconds() / 60))
    expires = "an hour" if 50 <= minutes <= 70 else (f"{round(minutes / 60)} hours" if minutes > 70 else f"{minutes} minutes")
    # Shown whether or not the email went (sign-in reliability, Joel, 26 Oct 2026): Copy or Text it.
    if outcome.delivered:
        flash(f"A link to choose a password was emailed to {user.email}. It works once and expires in {expires}. "
              "The same link is below, so you can text it if the email does not arrive.", "success")
    else:
        flash(f"The email to {user.email} was not delivered (email delivery is not set up here). Give "
              f"{user.display_name} the one-time link below yourself. It works once and expires in {expires}.", "error")
    one_time = {"url": f"{link_base_url()}{outcome.path}", "name": user.display_name, "email": user.email,
                "supplier_id": supplier_id, "expires_at": outcome.expires_at, "emailed": outcome.delivered,
                "place": "the Supplier Hub"}
    page = suppliers(one_time_link=one_time)
    return page, 200, {"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "same-origin"}


@supplier_office_bp.route("/suppliers/memberships/<int:membership_id>/revoke", methods=["POST"])
def revoke_user(membership_id):
    org_id = get_current_organization_id()
    membership = db.session.get(SupplierUserMembership, membership_id)
    if membership is None or ContractorSupplierAccount.query.filter_by(
            organization_id=org_id, supplier_id=membership.supplier_id).first() is None:
        abort(404)
    revoke_supplier_user(membership)
    flash("Supplier sign-in removed.", "success")
    return redirect(url_for("supplier_office.suppliers"))


# ------------------------------------------------------------------ requests on a project

@supplier_office_bp.route("/projects/<int:project_id>/supplier-requests")
def project_requests(project_id, *, concrete_error=None):
    project, org_id = _project(project_id)
    shares = (SupplierRequestShare.query.filter_by(organization_id=org_id, project_id=project.id)
              .order_by(SupplierRequestShare.sent_at.desc()).all())
    rows = []
    for share in shares:
        lines, blockers = order_lines(share)
        rows.append({"share": share, "order": purchase_order_for(share), "lines": lines, "blockers": blockers,
                     "events": share_events(share)})
    concrete = (ConcreteRequest.query.filter_by(organization_id=org_id, project_id=project.id)
                .order_by(ConcreteRequest.id.desc()).all())
    accounts = [a for a in _accounts(org_id) if a.status == "ACTIVE"]
    from app.services.supplier_hub import change_history, current_schedule, pending_change, upcoming_deliveries
    from app.models.supplier_portal import CHANGE_REASONS

    from app.services.supplier_hub import order_closure

    for row in rows:
        row["closure"] = order_closure(row["order"])
        if row["order"] is not None:
            row["schedule"] = current_schedule(row["order"])
            row["pending"] = pending_change(row["order"])
            row["changes"] = change_history(row["order"])
            from app.services.supplier_hub import delivery_address_drift
            row["address_drift"] = delivery_address_drift(row["order"])
    from app.services.supplier_hub import schedule_item_label, schedule_items_for_project

    schedule_options = [(item.id, schedule_item_label(item)) for item in schedule_items_for_project(project)]
    from app.services.supplier_hub import concrete_delivery, concrete_open_share

    concrete_deliveries = {c.id: concrete_delivery(c) for c in concrete}
    concrete_sent = {c.id: concrete_open_share(c) for c in concrete}
    from app.services import procurement_gate
    from app.services import guided_estimating as G
    from app.services import work_packages as WP

    gate_2 = procurement_gate.gate_2_passed(project)
    for row in rows:
        row["early_exception"] = procurement_gate.open_exception_for_share(row["share"])
    package_options = [(p.id, p.display_name) for p in WP.packages(G.get_guided(org_id, project.id))
                       if WP.package_participates(p)]
    from app.services.project_operating_lifecycle import project_is_closed

    return render_template("suppliers/project_requests.html", concrete_error=concrete_error, project=project, rows=rows, concrete=concrete,
                           gate_2=gate_2, project_closed=project_is_closed(project), package_options=package_options,
                           concrete_deliveries=concrete_deliveries, concrete_sent=concrete_sent,
                           schedule_options=schedule_options,
                           reasons=CHANGE_REASONS,
                           deliveries=upcoming_deliveries(organization_id=org_id, project_id=project.id),
                           accounts=accounts, placements=CONCRETE_PLACEMENT,
                           signed_in={a.supplier_id: supplier_has_sign_in(a.supplier_id) for a in accounts},
                           today=local_today())


@supplier_office_bp.route("/projects/<int:project_id>/supplier-quote-comparison")
def quote_comparison(project_id):
    """Side by side prices from every supplier that returned a quote. Read only."""
    from app.services.deck_takeoff import storage
    from app.services.quote_comparison import compare_responses, live_records

    project, org_id = _project(project_id)
    records = live_records(org_id, project.id, [r for r in storage.list_responses(org_id, project.id)
                                                if r.get("supplier_share_number")])
    return render_template("suppliers/quote_comparison.html", project=project,
                           comparison=compare_responses(records))


@supplier_office_bp.route("/projects/<int:project_id>/deck-takeoff/requests/<request_id>/send-to-supplier", methods=["POST"])
def send_material(project_id, request_id):
    project, _org = _project(project_id)
    try:
        share = send_material_request(project=project, request_id=request_id, user=current_user,
                                      needed_by=_date(request.form.get("needed_by"), "needed-by date", required=False))
    except SupplierHubError as exc:
        flash(str(exc), "error")
        return redirect(url_for("deck_takeoff.review", project_id=project.id))
    flash(f"Request {share.number} sent to {share.supplier.legal_name}. It is in their Supplier Hub inbox now.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id))


@supplier_office_bp.route("/projects/<int:project_id>/concrete-requests", methods=["POST"])
def create_concrete(project_id):
    project, _org = _project(project_id)
    concrete = None
    try:
        account_id = (request.form.get("contractor_supplier_account_id") or "").strip()
        if account_id:
            from app.services.supplier_hub import _account
            _account(project.organization_id, account_id)            # a bad supplier choice saves nothing
        concrete = create_concrete_request(project=project, user=current_user, form=request.form.to_dict())
        if account_id:
            share = send_concrete_request(concrete=concrete, account_id=account_id, user=current_user)
            flash(f"Concrete request {concrete.number} sent to {share.supplier.legal_name} ({share.number}).", "success")
        else:
            flash(f"Concrete request {concrete.number} saved. Send it to the concrete supplier when ready.", "success")
    except SupplierHubError as exc:
        if concrete is None:
            return project_requests(project_id, concrete_error=str(exc)), 400
        # The save committed before sharing failed. Never present another create form as a retry.
        flash(f"Request {concrete.number} was saved. Check it below before sending. {exc}", "error")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + "#concrete")


@supplier_office_bp.route("/projects/<int:project_id>/concrete-requests/<int:concrete_id>/send", methods=["POST"])
def send_concrete(project_id, concrete_id):
    project, org_id = _project(project_id)
    concrete = ConcreteRequest.query.filter_by(id=concrete_id, organization_id=org_id, project_id=project.id).first_or_404()
    try:
        share = send_concrete_request(concrete=concrete, user=current_user,
                                      account_id=request.form.get("contractor_supplier_account_id"))
    except SupplierHubError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Concrete request {concrete.number} sent to {share.supplier.legal_name} ({share.number}).", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + "#concrete")


def _share(project, org_id, share_id):
    return SupplierRequestShare.query.filter_by(id=share_id, organization_id=org_id, project_id=project.id).first_or_404()


@supplier_office_bp.route("/projects/<int:project_id>/supplier-requests/<int:share_id>/withdraw", methods=["POST"])
def withdraw(project_id, share_id):
    project, org_id = _project(project_id)
    share = _share(project, org_id, share_id)
    try:
        withdraw_share(share, user=current_user)
    except SupplierHubError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Request {share.number} withdrawn. The supplier no longer sees it.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id))


@supplier_office_bp.route("/projects/<int:project_id>/supplier-requests/<int:share_id>/order", methods=["POST"])
def order(project_id, share_id):
    project, org_id = _project(project_id)
    share = _share(project, org_id, share_id)
    try:
        po = place_order(share, user=current_user, delivery_date=request.form.get("delivery_date", ""),
                         site_contact=request.form.get("site_contact", ""), notes=request.form.get("notes", ""),
                         delivery_window=request.form.get("delivery_window", ""),
                         schedule_item_id=request.form.get("schedule_item_id") or None,
                         signature=signature_from_form(request.form, request),
                         guided_stage_id=request.form.get("guided_stage_id") or None)
    except SupplierHubError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Purchase order {po.number} signed and sent to {share.supplier.legal_name}. It is agreed when they sign and confirm it.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + f"#share-{share.id}")


@supplier_office_bp.route("/projects/<int:project_id>/supplier-requests/<int:share_id>/early-exception",
                          methods=["POST"])
def early_exception(project_id, share_id):
    """Gate 3 (30 Oct 2026): record a governed Early Procurement Exception before the customer accepts."""
    from app.services import procurement_gate

    project, org_id = _project(project_id)
    share = _share(project, org_id, share_id)
    try:
        exception = procurement_gate.record_early_exception(
            project, user=current_user, reason=request.form.get("reason", ""),
            proposed_commitment=request.form.get("proposed_commitment", ""),
            financial_exposure=request.form.get("financial_exposure", ""),
            approving_authority=request.form.get("approving_authority", ""), share_id=share.id)
    except procurement_gate.ProcurementGateError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Early Procurement Exception #{exception.id} recorded for {share.number} (exposure "
              f"${exception.financial_exposure:,.2f}, approved by {exception.approving_authority}). The order can be "
              "placed.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + f"#share-{share.id}")


def _own_supplier(supplier_id):
    org_id = get_current_organization_id()
    if ContractorSupplierAccount.query.filter_by(organization_id=org_id, supplier_id=supplier_id).first() is None:
        abort(404)
    return org_id, db.session.get(Supplier, supplier_id)


@supplier_office_bp.route("/suppliers/<int:supplier_id>/branding", methods=["POST"])
def save_branding(supplier_id):
    org_id, supplier = _own_supplier(supplier_id)
    upload = request.files.get("logo")
    data = None
    if upload is not None and upload.filename:
        data = upload.read(LOGO_MAX_BYTES + 1)
    try:
        save_supplier_brand(organization_id=org_id, supplier=supplier, actor_name=_actor(),
                            display_name=request.form.get("display_name", ""),
                            primary_color=request.form.get("primary_color", ""),
                            logo=data, remove_logo=request.form.get("remove_logo") == "yes")
    except SupplierHubError as exc:
        db.session.rollback()
        message = str(exc)
        if upload and upload.filename:
            message += " Choose the logo file again before saving."
        return suppliers(brand_retry=supplier_id, brand_error=message), 400
    else:
        flash(f"Branding saved. {supplier.legal_name}'s Supplier Hub area now shows it.", "success")
    return redirect(url_for("supplier_office.suppliers") + f"#supplier-{supplier.id}")


@supplier_office_bp.route("/suppliers/<int:supplier_id>/logo")
def office_logo(supplier_id):
    _org, supplier = _own_supplier(supplier_id)
    brand = supplier_brand(supplier.id)
    if brand is None or not brand.logo_bytes:
        abort(404)
    return Response(brand.logo_bytes, mimetype=brand.logo_mime,
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


# ------------------------------------------------------------------ delivery schedule

def _order_for(project, org_id, order_id):
    from app.models.supplier_portal import SupplierPurchaseOrder

    return SupplierPurchaseOrder.query.filter_by(id=order_id, organization_id=org_id, project_id=project.id).first_or_404()


def _change_for(project, org_id, change_id):
    from app.models.supplier_portal import SupplierDeliveryChange, SupplierPurchaseOrder

    change = db.session.get(SupplierDeliveryChange, change_id)
    if change is None:
        abort(404)
    _order_for(project, org_id, change.order_id)
    return change


@supplier_office_bp.route("/projects/<int:project_id>/orders/<int:order_id>/delivery-change", methods=["POST"])
def request_change(project_id, order_id):
    from app.services.supplier_hub import request_delivery_change

    project, org_id = _project(project_id)
    order = _order_for(project, org_id, order_id)
    try:
        request_delivery_change(order, side="CONTRACTOR", user=current_user, new_date=request.form.get("new_date", ""),
                                new_window=request.form.get("new_window", ""), reason=request.form.get("reason", ""),
                                note=request.form.get("note", ""), signature=signature_from_form(request.form, request))
    except SupplierHubError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    else:
        flash("Delivery change sent. The current delivery stands until the supplier accepts.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + f"#share-{order.share_id}")


@supplier_office_bp.route("/projects/<int:project_id>/delivery-changes/<int:change_id>/answer", methods=["POST"])
def answer_change(project_id, change_id):
    from app.services.supplier_hub import answer_delivery_change

    project, org_id = _project(project_id)
    change = _change_for(project, org_id, change_id)
    try:
        answer_delivery_change(change, side="CONTRACTOR", user=current_user, action=request.form.get("action", ""),
                               note=request.form.get("note", ""), counter_date=request.form.get("counter_date", ""),
                               counter_window=request.form.get("counter_window", ""),
                               counter_reason=request.form.get("counter_reason", "Other"),
                               signature=signature_from_form(request.form, request))
    except SupplierHubError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    else:
        flash("Answer sent to the supplier.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + f"#share-{change.order.share_id}")


@supplier_office_bp.route("/projects/<int:project_id>/delivery-changes/<int:change_id>/withdraw", methods=["POST"])
def withdraw_change(project_id, change_id):
    from app.services.supplier_hub import withdraw_delivery_change

    project, org_id = _project(project_id)
    change = _change_for(project, org_id, change_id)
    try:
        withdraw_delivery_change(change, side="CONTRACTOR", user=current_user)
    except SupplierHubError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    else:
        flash("Delivery change withdrawn.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + f"#share-{change.order.share_id}")


@supplier_office_bp.route("/projects/<int:project_id>/orders/<int:order_id>/cancel", methods=["POST"])
def cancel_order(project_id, order_id):
    from app.services.supplier_hub import cancel_order as cancel

    project, org_id = _project(project_id)
    order = _order_for(project, org_id, order_id)
    try:
        cancel(order, user=current_user, reason=request.form.get("reason", ""))
    except SupplierHubError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Order {order.number} cancelled. The supplier has been told.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + f"#share-{order.share_id}")


@supplier_office_bp.route("/projects/<int:project_id>/orders/<int:order_id>/delivered", methods=["POST"])
def mark_delivered(project_id, order_id):
    from app.services.supplier_hub import mark_order_delivered

    project, org_id = _project(project_id)
    order = _order_for(project, org_id, order_id)
    try:
        mark_order_delivered(order, side="CONTRACTOR", user=current_user,
                             delivered_on=request.form.get("delivered_on", ""), note=request.form.get("note", ""))
    except SupplierHubError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Order {order.number} marked delivered.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + f"#share-{order.share_id}")


@supplier_office_bp.route("/deliveries")
def deliveries():
    from app.services.supplier_hub import upcoming_deliveries

    org_id = get_current_organization_id()
    return render_template("suppliers/deliveries.html", deliveries=upcoming_deliveries(organization_id=org_id))


@supplier_office_bp.route("/account/text-messages", methods=["GET", "POST"])
def text_settings():
    from app.services.text_messages import TextSettingsError, contact_for, save_contact, texting_live

    if request.method == "POST":
        try:
            save_contact(current_user, mobile_phone=request.form.get("mobile_phone", ""),
                         opt_in=request.form.get("sms_opt_in") == "yes")
        except TextSettingsError as exc:
            flash(str(exc), "error")
        else:
            flash("Text settings saved.", "success")
            return redirect(url_for("supplier_office.text_settings"))
    return render_template("suppliers/text_settings.html", contact=contact_for(current_user),
                           configured=texting_live(), draft_phone=request.form.get("mobile_phone"),
                           draft_choice=request.form.get("sms_opt_in") == "yes" if request.method == "POST" else None)


@supplier_office_bp.route("/projects/<int:project_id>/supplier-requests/<int:share_id>/approve-quote", methods=["POST"])
def approve_quote(project_id, share_id):
    from app.services.supplier_hub import approve_concrete_quote

    project, org_id = _project(project_id)
    share = _share(project, org_id, share_id)
    try:
        approve_concrete_quote(share, user=current_user)
    except SupplierHubError as exc:
        flash(str(exc), "error")
    else:
        flash("Concrete quote approved. Placing the order is a separate step.", "success")
    return redirect(url_for("supplier_office.project_requests", project_id=project.id) + f"#share-{share.id}")


@supplier_office_bp.context_processor
def _signing_helpers():
    return signing_template_helpers()


@supplier_office_bp.route("/projects/<int:project_id>/supplier-signed/<int:request_id>.pdf")
def signed_document(project_id, request_id):
    """A purchase order or delivery change on this project: the signed copy once both sides signed."""
    from app.services.supplier_signing import document_for_contractor

    project, org_id = _project(project_id)
    from app.presentation.recovery import supplier_copy_unavailable
    from app.services.signing import SigningServiceError

    try:
        found = document_for_contractor(org_id, project.id, request_id)
    except SigningServiceError:
        return supplier_copy_unavailable(
            destination=url_for("supplier_office.project_requests", project_id=project.id),
            action="Back to supplier requests",
        )
    if found is None:
        abort(404)
    data, filename = found
    return Response(data, mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{filename}"', "Cache-Control": "private, no-store",
                             "X-Content-Type-Options": "nosniff"})


# ------------------------------------------------------------------ Gate 3: commitments (Joel, 30 Oct 2026)
@supplier_office_bp.route("/projects/<int:project_id>/commitments", methods=["GET", "POST"])
def commitments(project_id):
    """Subcontract commitments: propose, record an early exception, approve or reject, open for signature."""
    from app.models.procurement_governance import SubcontractCommitment
    from app.services import guided_estimating as G
    from app.services import procurement_gate as PG
    from app.services import work_packages as WP
    from app.services.subcontract_signing import SubcontractSigningError, open_subcontract_signing

    project, org_id = _project(project_id)
    here = url_for("supplier_office.commitments", project_id=project.id)
    error = None
    if request.method == "POST":
        action = request.form.get("action", "")
        form = request.form
        try:
            if action == "propose":
                PG.propose_subcontract(project, actor_name=_actor(), subcontractor_name=form.get("subcontractor_name", ""),
                                       scope_text=form.get("scope_text", ""), amount=form.get("amount", ""),
                                       guided_stage_id=form.get("guided_stage_id", type=int) or None,
                                       quote_reference=form.get("quote_reference", ""))
                flash("Commitment proposed. It waits for approval.", "success")
            else:
                commitment = SubcontractCommitment.query.filter_by(
                    id=form.get("commitment_id", type=int), project_id=project.id, organization_id=org_id).first_or_404()
                if action == "early_exception":
                    exception = PG.record_early_exception(project, user=current_user, reason=form.get("reason", ""),
                                              proposed_commitment=f"Subcontract: {commitment.subcontractor_name}",
                                              financial_exposure=form.get("financial_exposure", ""),
                                              approving_authority=form.get("approving_authority", ""),
                                              subcontract_commitment_id=commitment.id)
                    if exception.financial_exposure < commitment.amount:
                        flash(f"Exception recorded. The ${exception.financial_exposure:,.2f} limit is below "
                              f"the ${commitment.amount:,.2f} subcontract. Review the limit with the approving "
                              "authority before proceeding.", "warning")
                    else:
                        flash("Exception recorded. The subcontract still needs approval.", "success")
                elif action == "approve":
                    PG.approve_subcontract(commitment, user=current_user, note=form.get("note", ""))
                    flash(f"Commitment to {commitment.subcontractor_name} approved.", "success")
                elif action == "reject":
                    PG.reject_subcontract(commitment, actor_name=_actor(), note=form.get("note", ""))
                    flash(f"Commitment to {commitment.subcontractor_name} rejected.", "success")
                elif action == "sign":
                    open_subcontract_signing(commitment, user=current_user)
                    flash("The subcontract is ready for signature in CaliSIGN. Nothing has been sent.", "success")
                else:
                    abort(400)
        except (PG.ProcurementGateError, SubcontractSigningError) as exc:
            db.session.rollback()
            if action == "sign":
                flash(str(exc), "error")
                return redirect(here)
            error = str(exc)
        else:
            return redirect(here)
    rows = (SubcontractCommitment.query.filter_by(project_id=project.id, organization_id=org_id)
            .order_by(SubcontractCommitment.id.asc()).all())
    packages = WP.packages(G.get_guided(org_id, project.id))
    from app.services.project_operating_lifecycle import project_is_closed
    draft = request.form if error else {}
    failed_id = request.form.get("commitment_id", type=int) if error and action != "propose" else None
    if error and (project_is_closed(project) or (failed_id and not any(
            c.id == failed_id and c.status == "PROPOSED" for c in rows))
            or (action == "early_exception" and PG.gate_2_passed(project))):
        flash(error, "error")
        return redirect(here)
    return render_template("suppliers/commitments.html", project=project, rows=rows,
                           failed_id=failed_id, draft=draft, error=error,
                           project_closed=project_is_closed(project),
                           package_names={p.id: p.display_name for p in packages},
                           package_options=[(p.id, p.display_name) for p in packages if WP.package_participates(p)],
                           gate_2=PG.gate_2_passed(project), committed=PG.committed_by_package(project),
                           exceptions=PG.exceptions_for_project(project))
