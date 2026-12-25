"""Service calls (V2-056 quick job, V2-058 work orders, V2-059 urgent dispatch).

/service                       every call, urgent first; filter by status
/service/new                   log a call; add who and when to dispatch it in the same step
/service/<id>                  one call: assign or reschedule, move it forward, set pricing, cancel with a reason
Office members only (the Field wall keeps field-only members out of this blueprint)."""
from __future__ import annotations

from datetime import datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.models import Client
from app.models.company_admin import ClientContact, ClientLocation
from app.models.service_work_order import SWO_STATUS_LABELS, URGENCIES
from app.models.user import User, UserMembership
from app.services import service_work_orders as sw
from app.services.organizations import get_current_organization_id

service_bp = Blueprint("service_work_orders", __name__, url_prefix="/service")


def _org():
    return get_current_organization_id()


def _order_or_404(order_id):
    try:
        return sw.get(_org(), order_id)
    except sw.ServiceError:
        abort(404)


def _people(org):
    return (User.query.join(UserMembership, UserMembership.user_id == User.id)
            .filter(UserMembership.organization_id == org, UserMembership.is_active.is_(True), User.is_active.is_(True))
            .order_by(User.display_name).all())


def _when(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        raise sw.ServiceError("Enter the time as year-month-day and hour:minute.")


@service_bp.route("")
def index():
    status = request.args.get("status") or None
    orders = sw.list_orders(_org(), status=status if status in SWO_STATUS_LABELS else None)
    orders.sort(key=lambda o: (o.urgency != "URGENT", -o.id))
    return render_template("service_work_orders/index.html", orders=orders, labels=SWO_STATUS_LABELS, status=status)


@service_bp.route("/new", methods=["GET", "POST"])
def new():
    org = _org()
    form = request.form
    if request.method == "POST":
        try:
            start = _when(form.get("start"))
            order = sw.create(org, user=current_user, client_id=form.get("client_id"), location_id=form.get("location_id"),
                              contact_id=form.get("contact_id"), summary=form.get("summary", ""),
                              details=form.get("details", ""), urgency=form.get("urgency") or "NORMAL",
                              assign_to=form.get("assign_to") or None, start=start,
                              confirm_conflict=form.get("confirm_conflict") == "1")
        except sw.ServiceError as exc:
            flash(str(exc), "error")
        else:
            flash(f"Call {order.number} logged." + (" Dispatched." if order.status == "SCHEDULED" else ""), "success")
            return redirect(url_for("service_work_orders.detail", order_id=order.id))
    clients = Client.query.filter_by(organization_id=org).order_by(Client.name).all()
    return render_template("service_work_orders/new.html", clients=clients, people=_people(org), urgencies=URGENCIES,
                           locations=ClientLocation.query.filter_by(organization_id=org, is_active=True).order_by(ClientLocation.label).all(),
                           contacts=ClientContact.query.filter_by(organization_id=org, is_active=True).order_by(ClientContact.name).all(),
                           form=form)


@service_bp.route("/<int:order_id>")
def detail(order_id):
    order = _order_or_404(order_id)
    org = _org()
    from app.services.service_work_orders import TRANSITIONS
    return render_template("service_work_orders/detail.html", order=order, events=sw.history(org, order),
                           people=_people(org), next_steps=TRANSITIONS.get(order.status, ()), labels=SWO_STATUS_LABELS)


def _act(order_id, fn, ok):
    order = _order_or_404(order_id)
    try:
        fn(order)
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash(ok, "success")
    return redirect(url_for("service_work_orders.detail", order_id=order.id))


@service_bp.route("/<int:order_id>/assign", methods=["POST"])
def assign(order_id):
    return _act(order_id, lambda o: sw.assign(_org(), o.id, user=current_user, assign_to=request.form.get("assign_to"),
                                              start=_when(request.form.get("start")),
                                              confirm_conflict=request.form.get("confirm_conflict") == "1"), "Dispatched.")


@service_bp.route("/<int:order_id>/move", methods=["POST"])
def move(order_id):
    return _act(order_id, lambda o: sw.advance(_org(), o.id, request.form.get("to", ""), user=current_user,
                                               note=request.form.get("note", "")), "Updated.")


@service_bp.route("/<int:order_id>/pricing", methods=["POST"])
def pricing(order_id):
    return _act(order_id, lambda o: sw.set_pricing(_org(), o.id, user=current_user, mode=request.form.get("mode", ""),
                                                   flat_rate=request.form.get("flat_rate")), "Pricing saved.")


@service_bp.route("/<int:order_id>/cancel", methods=["POST"])
def cancel(order_id):
    return _act(order_id, lambda o: sw.cancel(_org(), o.id, user=current_user, reason=request.form.get("reason", "")),
                "Call cancelled.")
