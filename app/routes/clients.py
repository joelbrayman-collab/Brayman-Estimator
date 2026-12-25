import re

from flask import Blueprint, flash, redirect, render_template, request, url_for

from app import db
from app.models import Client
from app.services.organizations import get_current_organization_id

clients_bp = Blueprint("clients", __name__, url_prefix="/clients")


def _options(**extra):
    from app.services.clients import form_options

    return {**form_options(), **extra}


_BACK_TO = re.compile(r"^/(?:|operations/attention|projects/\d+)$")


def _return_to():
    """A page that sent the person here (Attention's "Complete information", a project, a wizard step) and wants
    them back after Save. Only these paths on this site are accepted."""
    from app.services.return_path import guided_return_path

    raw = (request.values.get("return_to") or "").strip()
    wizard_or_guided = guided_return_path(raw)
    if wizard_or_guided:
        return wizard_or_guided
    if raw.startswith("//") or "\\" in raw or "://" in raw:
        return None
    path = raw.split("#", 1)[0].split("?", 1)[0]
    return path if _BACK_TO.match(path) else None


@clients_bp.route("/")
def list_clients():
    org_id = get_current_organization_id()
    from app.services.time_entry import customer_clients_only  # the own-company record is not a customer

    clients = customer_clients_only(Client.query.filter_by(organization_id=org_id), org_id).order_by(Client.name.asc()).all()
    return render_template("clients/list.html", clients=clients)


@clients_bp.route("/new", methods=["GET", "POST"])
def create_client():
    from app.services import clients as C

    if request.method == "POST":
        fields = C.fields_from_form(request.form)
        try:
            client = C.create_client(get_current_organization_id(), fields)
        except C.ClientError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return render_template("clients/form.html", form=fields, return_to=_return_to(), **_options())
        missing = C.missing_information(client)
        flash("Client created successfully." + (f" Still to add: {', '.join(missing).lower()} (listed under What needs my "
                                   "attention)." if missing else ""), "success")
        return redirect(_return_to() or url_for("clients.list_clients"))

    return render_template("clients/form.html", form={}, return_to=_return_to(), **_options())


@clients_bp.route("/<int:client_id>", methods=["GET", "POST"])
def edit_client(client_id):
    from app.services import clients as C

    client = Client.query.filter_by(
        id=client_id,
        organization_id=get_current_organization_id(),
    ).first_or_404()

    if request.method == "POST":
        fields = C.fields_from_form(request.form)
        try:
            C.update_client(client, fields)
        except C.ClientError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return render_template("clients/form.html", client=client, form=fields, return_to=_return_to(),
                                   missing=C.missing_information(client),
                                   project_addresses=C.project_address_options(client), **_options())
        missing = C.missing_information(client)
        flash("Client updated successfully." + (f" Still to add: {', '.join(missing).lower()}." if missing else ""), "success")
        return redirect(_return_to() or url_for("clients.list_clients"))

    return render_template(
        "clients/form.html",
        client=client,
        form=C.stored_fields(client),
        missing=C.missing_information(client),
        return_to=_return_to(),
        project_addresses=C.project_address_options(client),
        **_options(),
    )


# ---- V2-016 / V2-017: several contacts and several service sites per customer ---------------------------------
def _own_client_or_404(client_id):
    return Client.query.filter_by(id=client_id, organization_id=get_current_organization_id()).first_or_404()


def _plain(code):
    return {
        "NAME_REQUIRED": "Give the contact a name.", "LABEL_REQUIRED": "Give the site a name, for example Main office or 12 Elm St.",
        "UNKNOWN_CLIENT": "That customer was not found.", "UNKNOWN_CONTACT": "That contact was not found.",
        "UNKNOWN_LOCATION": "That site was not found.", "CONTACT_INACTIVE": "That contact has been removed.",
    }.get(code, "That could not be saved.")


def _sites_page(client, *, form=None, status=200):
    from app.services import company_admin as CA

    org = get_current_organization_id()
    return render_template(
        "clients/contacts_sites.html", client=client, form=form or {},
        contacts=CA.contacts_for(org, client.id), sites=CA.locations_for(org, client.id),
        removed_contacts=[c for c in CA.contacts_for(org, client.id, include_inactive=True) if not c.is_active],
        removed_sites=[s for s in CA.locations_for(org, client.id, include_inactive=True) if not s.is_active],
    ), status


def _do(client_id, action, ok):
    from app.services import company_admin as CA

    client = _own_client_or_404(client_id)
    try:
        action(CA, get_current_organization_id(), client)
        db.session.commit()
        flash(ok, "success")
    except CA.CompanyAdminError as exc:
        db.session.rollback()
        flash(_plain(str(exc)), "error")
        return _sites_page(client, form=request.form, status=400)
    return redirect(url_for("clients.contacts_sites", client_id=client_id))


@clients_bp.route("/<int:client_id>/contacts-sites")
def contacts_sites(client_id):
    return _sites_page(_own_client_or_404(client_id))


@clients_bp.route("/<int:client_id>/contacts", methods=["POST"])
def add_contact(client_id):
    f = request.form
    return _do(client_id, lambda CA, org, c: CA.add_contact(
        org, c.id, name=f.get("name"), role_title=(f.get("role_title") or None), email=(f.get("email") or None),
        phone=(f.get("phone") or None), is_primary=f.get("is_primary") == "yes", notes=(f.get("notes") or None)), "Contact added.")


@clients_bp.route("/<int:client_id>/contacts/<int:contact_id>/primary", methods=["POST"])
def primary_contact(client_id, contact_id):
    return _do(client_id, lambda CA, org, c: CA.set_primary_contact(org, _contact_of(c, contact_id)), "Main contact changed.")


@clients_bp.route("/<int:client_id>/contacts/<int:contact_id>/remove", methods=["POST"])
def remove_contact(client_id, contact_id):
    return _do(client_id, lambda CA, org, c: CA.deactivate_contact(org, _contact_of(c, contact_id)), "Contact removed.")


@clients_bp.route("/<int:client_id>/sites", methods=["POST"])
def add_site(client_id):
    f = request.form
    return _do(client_id, lambda CA, org, c: CA.add_location(
        org, c.id, label=f.get("label"), street_address=(f.get("street_address") or None), unit=(f.get("unit") or None),
        city=(f.get("city") or None), province_state=(f.get("province_state") or None), postal_code=(f.get("postal_code") or None),
        is_billing=f.get("is_billing") == "yes", is_service=f.get("is_service") != "no", access_notes=(f.get("access_notes") or None)),
        "Site added.")


@clients_bp.route("/<int:client_id>/sites/<int:site_id>/remove", methods=["POST"])
def remove_site(client_id, site_id):
    return _do(client_id, lambda CA, org, c: CA.deactivate_location(org, _site_of(c, site_id)), "Site removed.")


def _contact_of(client, contact_id):
    """Only a contact that belongs to this customer; anything else is the same answer as 'not found'."""
    from app.models.company_admin import ClientContact

    row = ClientContact.query.filter_by(id=contact_id, client_id=client.id, organization_id=client.organization_id).first()
    if row is None:
        from app.services.company_admin import CompanyAdminError

        raise CompanyAdminError("UNKNOWN_CONTACT")
    return row.id


def _site_of(client, site_id):
    from app.models.company_admin import ClientLocation

    row = ClientLocation.query.filter_by(id=site_id, client_id=client.id, organization_id=client.organization_id).first()
    if row is None:
        from app.services.company_admin import CompanyAdminError

        raise CompanyAdminError("UNKNOWN_LOCATION")
    return row.id
