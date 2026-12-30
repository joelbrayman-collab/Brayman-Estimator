"""Platform owner: companies on this instance, and creating a new one (V2-001). Only the Instance Owner of ORG-001."""
from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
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
                additional_trades=form.getlist("additional_trade"),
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
    enabled = trade_profiles.enabled_profiles(org.id)
    keys = {profile.key for profile in enabled}
    return render_template("platform/company_setup.html", org=org, steps=cp.setup_progress(org.id),
                           enabled=enabled, primary=trade_profiles.primary_profile(org.id),
                           available=[profile for profile in _trades() if profile.key not in keys])


@platform_companies_bp.route("/<org_id>/trades", methods=["POST"])
def add_trade(org_id):
    from sqlalchemy.exc import IntegrityError
    from app import db
    from app.models.organization import Organization

    org = db.session.get(Organization, org_id)
    if org is None:
        abort(404)
    key = request.form.get("trade_key", "").strip()
    try:
        if any(profile.key == key for profile in trade_profiles.enabled_profiles(org_id)):
            flash("That trade is already enabled.", "info")
        else:
            trade_profiles.enable_trade(org_id, key, user_id=current_user.id)
            db.session.commit()
            flash("Trade enabled. Existing prices are unchanged.", "success")
    except trade_profiles.TradeProfileError:
        db.session.rollback()
        flash("Choose an available trade.", "error")
    except IntegrityError:
        db.session.rollback()
        if not any(profile.key == key for profile in trade_profiles.enabled_profiles(org_id)):
            raise
        flash("That trade is already enabled.", "info")
    return redirect(url_for("platform_companies.setup", org_id=org_id))


@platform_companies_bp.route("/<org_id>/details", methods=["POST"])
def details(org_id):
    from app.models.organization import Organization
    from app import db
    if db.session.get(Organization, org_id) is None:
        abort(404)
    try:
        cp.update_company_details(current_user, org_id, address=request.form.get("address"), region=request.form.get("region"))
    except cp.ProvisioningError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    else:
        flash("Company details saved.", "success")
    return redirect(url_for("platform_companies.setup", org_id=org_id))
