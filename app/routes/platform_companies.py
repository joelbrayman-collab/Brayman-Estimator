"""Platform owner: companies on this instance, and creating a new one (V2-001). Only the Instance Owner of ORG-001."""
from __future__ import annotations

from flask import Blueprint, abort, flash, render_template, request
from flask_login import current_user

from app.services import company_provisioning as cp
from app.services import trade_profiles

platform_companies_bp = Blueprint("platform_companies", __name__, url_prefix="/platform/companies")


@platform_companies_bp.before_request
def _owner_only():
    if not getattr(current_user, "is_authenticated", False):
        from app import login_manager
        return login_manager.unauthorized()
    if not cp.can_provision(current_user):
        abort(404)  # other companies are not told this area exists


def _trades():
    trade_profiles.seed_starter_profiles()
    from app.models.trade_profile import TradeProfile
    return TradeProfile.query.filter_by(is_active=True).order_by(TradeProfile.name).all()


@platform_companies_bp.route("")
def index():
    return render_template("platform/companies.html", companies=cp.companies())


@platform_companies_bp.route("/new", methods=["GET", "POST"])
def new():
    form, result = request.form, None
    if request.method == "POST":
        try:
            result = cp.provision_company(
                current_user, legal_name=form.get("legal_name"), display_name=form.get("display_name"),
                admin_email=form.get("admin_email"), admin_name=form.get("admin_name"), trade_key=form.get("trade_key"),
                region=form.get("region"), currency=form.get("currency") or "CAD", address=form.get("address"))
        except cp.ProvisioningError as exc:
            flash(str(exc), "error")
    return render_template("platform/new_company.html", trades=_trades(), form=form, result=result)


@platform_companies_bp.route("/<org_id>/setup")
def setup(org_id):
    from app.models.organization import Organization
    from app import db
    org = db.session.get(Organization, org_id)
    if org is None:
        abort(404)
    return render_template("platform/company_setup.html", org=org, steps=cp.setup_progress(org.id))
