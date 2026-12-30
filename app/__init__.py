import mimetypes
import os
import re
import tempfile

from app.sqlite_runtime import prefer_modern_sqlite

prefer_modern_sqlite()  # before SQLAlchemy loads: the training server's system SQLite is 3.26 (see app/sqlite_runtime.py)

mimetypes.add_type("application/manifest+json", ".webmanifest")

from flask import Flask, abort, g, redirect, request, send_from_directory, session, url_for
from flask_login import LoginManager, current_user
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()

DEVELOPMENT_SECRET_KEY = "development-secret-key"
TESTING_FALLBACK_SECRET_KEY = "test-secret-key"


class SecretKeyConfigError(RuntimeError):
    """Non-development SECRET_KEY is missing or is the committed development value."""


class HostedDatabaseConfigError(RuntimeError):
    """Hosted mode was requested without an explicit database URI."""


_TRUTHY_FLAGS = {"1", "true", "yes", "on"}
LOCAL_DATABASE_URI = "sqlite:///brayman_estimator.db"


def _env_flag(name: str) -> bool:
    return str(os.environ.get(name, "")).strip().lower() in _TRUTHY_FLAGS


def _flag_value(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in _TRUTHY_FLAGS
    return bool(value)


def _is_hosted(app: Flask) -> bool:
    """Hosted mode is explicit. Debug off is not this signal."""
    if "CALIBRAYTAI_HOSTED" in app.config:
        return _flag_value(app.config.get("CALIBRAYTAI_HOSTED"))
    return _env_flag("CALIBRAYTAI_HOSTED")


def _apply_hosted_database(app: Flask) -> None:
    """Require an explicit URI only in hosted mode. Local mode ignores it."""
    if not _is_hosted(app):
        return
    if "CALIBRAYTAI_DATABASE_URI" in app.config:
        raw = app.config.get("CALIBRAYTAI_DATABASE_URI")
    else:
        raw = os.environ.get("CALIBRAYTAI_DATABASE_URI")
    uri = "" if raw is None else str(raw).strip()
    if not uri:
        raise HostedDatabaseConfigError(
            "CALIBRAYTAI_DATABASE_URI must be supplied for hosted operation."
        )
    app.config["SQLALCHEMY_DATABASE_URI"] = uri


def _apply_hosted_session_cookies(app: Flask) -> None:
    if not _is_hosted(app):
        return
    app.config["SESSION_COOKIE_SECURE"] = True
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


def _apply_secret_key(app: Flask) -> None:
    testing = bool(app.config.get("TESTING"))
    debug = bool(app.debug) or bool(app.config.get("DEBUG")) or _env_flag("FLASK_DEBUG")
    secret = app.config.get("SECRET_KEY")
    if secret is None or secret == "":
        env_secret = os.environ.get("SECRET_KEY")
        secret = env_secret if env_secret else None

    if _is_hosted(app):
        if not secret:
            raise SecretKeyConfigError(
                "SECRET_KEY must be supplied for hosted operation."
            )
        if secret == DEVELOPMENT_SECRET_KEY:
            raise SecretKeyConfigError(
                "SECRET_KEY must not be the committed development secret "
                "in hosted operation."
            )
        app.config["SECRET_KEY"] = secret
        return

    if testing:
        app.config["SECRET_KEY"] = secret or TESTING_FALLBACK_SECRET_KEY
        return

    if debug:
        app.config["SECRET_KEY"] = secret or DEVELOPMENT_SECRET_KEY
        return

    if not secret:
        raise SecretKeyConfigError(
            "SECRET_KEY must be supplied for non-development operation."
        )
    if secret == DEVELOPMENT_SECRET_KEY:
        raise SecretKeyConfigError(
            "SECRET_KEY must not be the committed development secret "
            "in non-development operation."
        )
    app.config["SECRET_KEY"] = secret


_BUILD_API_POST_RE = re.compile(
    r"^/api/v1/projects/\d+/field-events"
    r"(/\d+/(originals|derived/\d+/(confirm|reject)))?$"
)


def _is_api_request() -> bool:
    path = request.path or ""
    return path == "/api" or path.startswith("/api/")


def _is_allowed_build_api_post() -> bool:
    if request.method != "POST":
        return False
    return bool(_BUILD_API_POST_RE.fullmatch(request.path or ""))


def _field_only_wall(endpoint, organization_id):
    """Field crew (a membership marked FIELD_ONLY, Joel 21 Oct 2026) reach only the Field pages and
    their own account pages. Any other page redirects to Field Today; any other POST or API call is
    refused with 403. Users without the mark are not affected."""
    from app.services.access_domains import field_only_endpoint_allowed, user_is_field_only

    if not user_is_field_only(current_user, organization_id):
        g.field_only = False
        return None
    g.field_only = True
    if field_only_endpoint_allowed(endpoint):
        return None
    if _is_api_request():
        from app.services.shared_api import api_error

        return api_error("Not available to field users.", 403)
    if request.method in ("GET", "HEAD"):
        # The office Workflow Guide sends a Field sign-in to the Field workflow (21 Oct 2026).
        if endpoint == "workflow_map.contractor":
            return redirect(url_for("field.workflow"))
        return redirect(url_for("field.today"))
    abort(403)


def _apply_logging(app: Flask) -> None:
    """Send application errors and warnings to stderr, which Render keeps in its logs."""
    import logging

    if app.config.get("TESTING"):
        return
    if not any(isinstance(h, logging.StreamHandler) for h in app.logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)


def _register_office_auth(app: Flask) -> None:
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please sign in to continue."
    login_manager.login_message_category = "login_required"
    # Useful Calculators pages send a signed-out phone to that app's own sign-in, not the office one, so the
    # Home Screen app never leaves its scope (22 Oct 2026). Same check, same "next" back to the page.
    # Site Plans (23 Oct 2026) does the same: its Home Screen app signs in at /site-plans/sign-in.
    login_manager.blueprint_login_views = {"useful_calculators": "useful_calculators.sign_in",
                                           "site_plans": "site_plans.sign_in"}

    @login_manager.user_loader
    def load_user(user_id):
        from app.services.auth import load_user_for_session

        return load_user_for_session(user_id)

    @app.before_request
    def reject_api_mutating_methods():
        from app.services.shared_api import ERROR_METHOD_NOT_ALLOWED, api_error

        if _is_api_request() and request.method not in ("GET", "HEAD", "OPTIONS"):
            if _is_allowed_build_api_post():
                return None
            return api_error(ERROR_METHOD_NOT_ALLOWED, 405)
        return None

    csrf.init_app(app)

    from app.presentation.project_type_labels import apply_project_type_labels

    apply_project_type_labels()  # "Custom project" (15 Nov 2026): presentation wording, not a model change

    from app.cli.auth import auth_cli
    from app.cli.build import build_cli
    from app.cli.legal_content import legal_content_cli
    from app.cli.signing import signing_cli
    from app.services import revision_display  # noqa: F401  (attaches the plain document name for saved copies)
    from app.routes.auth import auth_bp

    app.register_blueprint(auth_bp)
    app.cli.add_command(auth_cli)
    app.cli.add_command(build_cli)
    app.cli.add_command(legal_content_cli)
    app.cli.add_command(signing_cli)
    from app.training.environment import register_cli as register_training_cli

    register_training_cli(app)

    # 30-minute inactivity sign-out (Joel, 18 Oct 2026). Runs before the sign-in wall, so an idle
    # session is ended first and the wall then treats the request as signed out.
    from flask_login import user_logged_in, user_logged_out

    from app.services.session_timeout import (
        SESSION_LAST_ACTIVITY_KEY,
        enforce_idle_timeout,
        mark_activity,
        page_settings,
    )

    from app.services.mfa_enforcement import clear as clear_mfa, gate as _mfa_gate

    # Office and standalone phone apps share a session. Second-factor state
    # belongs only to the current sign-in, regardless of which app ends it.
    def _signed_in(_sender, **_extra):
        clear_mfa()
        mark_activity()

    def _signed_out(_sender, **_extra):
        clear_mfa()
        session.pop(SESSION_LAST_ACTIVITY_KEY, None)

    # weak=False: these handlers are local to create_app and would otherwise be garbage-collected.
    user_logged_in.connect(_signed_in, app, weak=False)
    user_logged_out.connect(_signed_out, app, weak=False)
    app.before_request(enforce_idle_timeout)

    app.before_request(_mfa_gate)  # V2-101: administrators finish two-factor first (off unless V2_ENFORCE_ADMIN_MFA)

    from app.services.local_time import register as register_local_time

    register_local_time(app)

    from app.services.commercial_context import delivery_model_label

    app.add_template_filter(delivery_model_label, "delivery_model_label")

    from app.services.project_plan_link import field_plan_link, office_plan_link

    app.add_template_global(office_plan_link, "office_plan_link")
    app.add_template_global(field_plan_link, "field_plan_link")

    from app.services.project_lead import lead_name as project_lead_name

    app.add_template_global(project_lead_name, "project_lead_name")

    def _project_site_label(project):
        from app.services.company_admin import project_site

        row = project_site(project.organization_id, project)
        return row.label if row is not None else ""

    app.add_template_global(_project_site_label, "project_site_label")

    from app.presentation.availability import availability_label

    app.add_template_filter(availability_label, "availability_label")

    from app.services.company_admin import address_line

    app.add_template_filter(address_line, "site_address")

    # CaliSIGN (28 Oct 2026): the status of a document's signing request, read from the signing engine's records.
    from app.services.calisign import client_signer_prefill, company_name, office_view, sms_default_people, sms_recipients, supplier_status

    app.add_template_global(office_view, "calisign_view")
    app.add_template_global(client_signer_prefill, "calisign_client_prefill")
    app.add_template_global(sms_recipients, "calisign_sms_recipients")
    app.add_template_global(sms_default_people, "calisign_sms_default_people")
    app.add_template_global(supplier_status, "calisign_supplier_status")
    app.add_template_global(company_name, "calisign_company")

    def platform_name():
        """The name in the browser tab and page chrome: Brayman's own wording for ORG-001 (approved UI unchanged), the
        product name for every other company (V2-002)."""
        from app.services.organizations import DEFAULT_ORGANIZATION_ID, get_current_organization_id
        try:
            return "Brayman Construction Platform" if get_current_organization_id() == DEFAULT_ORGANIZATION_ID else "CalibraytAI"
        except Exception:
            return "Brayman Construction Platform"

    app.add_template_global(platform_name, "platform_name")

    def recipient_contacts(project):
        """The project's customer's saved contacts with an email, for the Send-to picker (V2-016)."""
        from app.services.organizations import get_current_organization_id
        from app.services.recipients import contact_options

        client = getattr(project, "client", None) if project is not None else None
        try:
            return contact_options(get_current_organization_id(), getattr(client, "id", None))
        except Exception:  # noqa: BLE001 - the picker is optional
            return []

    app.add_template_global(recipient_contacts, "recipient_contacts")
    from app.services.change_order_review import cc_addresses_for_customer_email

    app.add_template_global(cc_addresses_for_customer_email, "calisign_cc_addresses")

    # Project identity (30 Oct 2026): Brayman Project # / Client Project # from the project record, for documents.
    from app.services.project_identity import reference_line, reference_pairs

    app.add_template_global(reference_line, "project_reference_line")
    app.add_template_global(reference_pairs, "project_reference_pairs")
    from app.services.winter_job import summary as winter_summary

    app.add_template_global(winter_summary, "winter_summary")

    @app.context_processor
    def _session_timeout_settings():
        return {"session_timeout": page_settings()}

    @app.context_processor
    def _project_economics_visibility():
        """FG-042 S2b: templates ask this before showing any project cost, price or profit figure."""
        def project_economics_visible():
            from flask_login import current_user

            from app.services.financial_access import can_view_project_economics
            from app.services.organizations import OrganizationAccessError, get_current_organization_id

            try:
                return can_view_project_economics(current_user, get_current_organization_id())
            except OrganizationAccessError:
                return False

        def project_baseline_visible():
            """The project baseline holds loaded labour rates: owner or System Administrator only."""
            from flask_login import current_user

            from app.services.financial_access import can_view_employee_cost
            from app.services.organizations import OrganizationAccessError, get_current_organization_id

            try:
                return can_view_employee_cost(current_user, get_current_organization_id())
            except OrganizationAccessError:
                return False

        return {"project_economics_visible": project_economics_visible,
                "project_baseline_visible": project_baseline_visible}

    def _remember_training_return(request, session):
        raw = (request.args.get("tc_back") or "").strip()
        if (raw.startswith("/training/lessons/") and len(raw) <= 200 and "//" not in raw and "\\" not in raw
                and "://" not in raw and "\n" not in raw and "\r" not in raw):
            session["tc_return"] = raw

    @app.before_request
    def _keep_training_return():
        """The way back to the lesson step is kept when a page answers with a redirect (for example the Field job
        confirmation) before it ever draws a page, so the next page still offers it (Codex train314/315)."""
        from app.training.service import enabled

        from flask import request, session

        if enabled(app) and request.args.get("tc_back"):
            _remember_training_return(request, session)

    @app.context_processor
    def _training_site():
        from app.training.service import enabled

        from flask import request, session

        on = enabled(app)
        ret = focus = None
        if on:
            _remember_training_return(request, session)
            ret = session.get("tc_return")
            f = (request.args.get("tc_focus") or "").strip()
            focus = f if f and len(f) <= 60 and all(c.isalnum() or c in "_.-" for c in f) else None
        practice = None
        if on:
            # Signed in as a training administrator's supplier practice login (24 Oct 2026): the way back.
            from flask_login import current_user

            from app.training.practice import is_practice_login, marker_for

            if getattr(current_user, "is_authenticated", False) and is_practice_login(current_user):
                marker = marker_for(current_user._get_current_object())
                practice = {"admin": marker["admin"].display_name, "back": ret or marker["back"]} if marker else None
        return {"training_site": on, "training_return": ret, "training_focus": focus, "training_practice": practice}

    @app.before_request
    def protect_office_routes():
        from app.services.organizations import (
            OrganizationAccessError,
            resolve_membership_organization_id,
        )
        from app.services.shared_api import (
            ERROR_AUTHENTICATION_REQUIRED,
            ERROR_ORGANIZATION_CONTEXT,
            api_error,
        )

        endpoint = request.endpoint
        if request.path == "/favicon.ico" or endpoint in (
            "static",
            "field_service_worker",
            "auth.login",
            "auth.logout",
            "auth.forgot_password",
            "auth.forgot_password_sent",
            "auth.reset_password",
            "auth.reset_password_form",  # the set-password link; its credential is in the form body
            "auth.reset_password_complete",
            "favicon",
            "session_status.status",
            "session_status.keepalive",
            "calendar_feed.feed",  # secret-key calendar feed for Outlook / Google / Apple Calendar
            # Useful Calculators, 22 Oct 2026. The dashboard shows only the public calculators to a signed-out
            # visitor, and its sign-in is the office check kept inside the Home Screen app's scope.
            "useful_calculators.index",
            "useful_calculators.sign_in",
            # Site Plans, 23 Oct 2026: its sign-in (the office check inside the Home Screen app's scope) and its
            # service worker script (static code, like field_service_worker; no plan or company data).
            "site_plans.sign_in",
            "site_plans.service_worker",
            # SMS schedule notices, 22 Oct 2026: Twilio's delivery reports and replies. No sign-in; each
            # request must carry a valid X-Twilio-Signature (app/services/text_messages.py), else 403.
            "sms_notifications.twilio_status",
            "sms_notifications.twilio_inbound",
            # Sign-in reliability, 26 Oct 2026: Postmark's delivery, bounce and spam-complaint reports. No sign-in;
            # each request must carry the webhook's HTTP Basic credentials (app/services/email_delivery.py).
            "email_webhooks.postmark",
            "project_export_api.pending",
            "project_export_api.file",
            "project_export_api.done",
            "project_export_api.failed",
        ):
            return None
        if endpoint is not None and (
            endpoint.startswith("sign.")
            or endpoint.startswith("proposal_link.")
            or endpoint.startswith("co_review_link.")
            or endpoint.startswith("walkthrough.")
            or endpoint.startswith("decision_tools.")
            or endpoint.startswith("quick_quote_link.")  # a contractor customer reviews a quick quote
            or endpoint.startswith("supplier_quote_link.")  # a supplier's customer approves a quotation (20 Oct 2026)
            # One CalibraytAI identity (26 Oct 2026): server-to-server calls from the Training Centre. No sign-in
            # session; every request must carry a known site's credentials (app/routes/identity_api.py).
            or endpoint.startswith("identity_api.")
        ):
            return None
        # Training & Acceptance Centre (21 Oct 2026): only on the training site; the blueprint checks the
        # site switch, sign-in and roles itself, for contractor and supplier trainees alike.
        if endpoint is not None and endpoint.startswith("training."):
            return None
        # Supplier Hub (ADR-047, Joel 17 Oct 2026): suppliers sign in separately and land in their
        # own workspace. Office pages refuse them; supplier pages refuse office users.
        from app.services.supplier_hub import principal_class

        if endpoint is not None and endpoint.startswith(("supplier_portal.", "supplier_pro_desk.")):
            if endpoint in ("supplier_portal.login", "supplier_portal.logout"):
                return None
            if not current_user.is_authenticated:
                return redirect(url_for("supplier_portal.login", next=request.path))
            if principal_class(current_user) != "SUPPLIER":
                abort(403)
            return None
        if current_user.is_authenticated:
            principal = principal_class(current_user)
            if principal == "CONFLICT":
                if _is_api_request():
                    return api_error(ERROR_ORGANIZATION_CONTEXT, 403)
                abort(403)
            if principal == "SUPPLIER":
                if _is_api_request():
                    return api_error(ERROR_ORGANIZATION_CONTEXT, 403)
                return redirect(url_for("supplier_portal.home"))
        if _is_api_request():
            if not current_user.is_authenticated:
                return api_error(ERROR_AUTHENTICATION_REQUIRED, 401)
            try:
                g.organization_id = resolve_membership_organization_id(current_user)
            except OrganizationAccessError:
                return api_error(ERROR_ORGANIZATION_CONTEXT, 403)
            return _field_only_wall(endpoint, g.organization_id)
        if endpoint is None:
            if not current_user.is_authenticated:
                return login_manager.unauthorized()
            return None
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        try:
            g.organization_id = resolve_membership_organization_id(current_user)
        except OrganizationAccessError:
            abort(403)
        return _field_only_wall(endpoint, g.organization_id)

    from werkzeug.exceptions import HTTPException
    from app.presentation.recovery import browser_error

    @app.errorhandler(HTTPException)
    def recover_browser_error(err):
        if _is_api_request():
            return err.get_response()
        return browser_error(err)

    @app.errorhandler(CSRFError)
    def recover_login_page(err):
        # CSRFProtect already rejected the POST. Never run sign_in or forward its body.
        if request.endpoint != "auth.login" or request.method != "POST":
            if request.method == "POST" and request.endpoint in (
                "supplier_portal.login", "site_plans.sign_in", "useful_calculators.sign_in"
            ) and err.description in ("The CSRF token has expired.", "The CSRF session token is missing."):
                from flask import flash
                flash("Your login page has expired. Please sign in again.", "error")
                return redirect(url_for(request.endpoint), code=303)
            return recover_browser_error(err)
        from flask import flash, render_template

        expired = err.description in ("The CSRF token has expired.", "The CSRF session token is missing.")
        app.logger.info("Sign-in form rejected (%s)", "expired" if expired else "invalid")
        if expired:
            flash("Your login page has expired. Please sign in again.", "login_recovery")
            return redirect(url_for("auth.login"), code=303)
        flash("We could not verify this login page. Please sign in again.", "login_recovery")
        return render_template("auth/login.html", opening_v1=None), 400

    @app.after_request
    def prevent_stale_login_page(response):
        if request.endpoint == "auth.login":
            response.cache_control.no_store = True
        return response

    @app.errorhandler(404)
    def handle_404(err):
        from app.services.shared_api import ERROR_NOT_FOUND, api_error

        if _is_api_request():
            return api_error(ERROR_NOT_FOUND, 404)
        return browser_error(err)

    @app.errorhandler(405)
    def handle_405(err):
        from app.services.shared_api import ERROR_METHOD_NOT_ALLOWED, api_error

        if _is_api_request():
            return api_error(ERROR_METHOD_NOT_ALLOWED, 405)
        return browser_error(err)

    @app.errorhandler(500)
    def handle_500(err):
        """Production error page: the database session is rolled back, the error is
        logged with a short reference kept out of browser pages."""
        import uuid

        reference = uuid.uuid4().hex[:8].upper()
        original = getattr(err, "original_exception", None) or err
        try:
            db.session.rollback()
        except Exception:  # pragma: no cover - the rollback must never hide the error page
            pass
        app.logger.error(
            "Unhandled error %s on %s %s", reference, request.method, request.endpoint, exc_info=original
        )
        if _is_api_request():
            from flask import jsonify

            return jsonify({"error": "Server error.", "reference": reference}), 500
        return browser_error(err)


# Storage roots a TESTING app gets as temporary folders when the test names none (config key, folder prefix).
_TESTING_TEMP_ROOTS = (
    ("BRAND_LOGO_ROOT", "calibai-brand-logos-"),
    ("BUILD_ORIGINAL_ROOT", "calibai-build-originals-"),
    ("BUILD_RENDITION_ROOT", "calibai-build-renditions-"),
    ("QUICKBOOKS_PACKAGE_ROOT", "calibai-quickbooks-packages-"),
    ("CONTRACT_ARTIFACT_ROOT", "calibai-generated-contracts-"),
    ("SIGNING_ARTIFACT_ROOT", "calibai-signing-artifacts-"),
    ("DOCUMENT_ROOT", "calibai-documents-"),  # company documents (31 Oct 2026)
    ("MAIL_CAPTURE_ROOT", "calibai-mail-capture-"),
    ("PLAN_UPLOAD_ROOT", "calibai-plan-uploads-"),
    ("HISTORICAL_UPLOAD_ROOT", "calibai-historical-uploads-"),
    ("DECK_TAKEOFF_ROOT", "calibai-deck-takeoff-"),
)


def _testing_temp_dir(app, prefix):
    """TESTING only: a temporary folder that is deleted with its app (or at process exit, whichever is first)."""
    import shutil
    import weakref

    path = tempfile.mkdtemp(prefix=prefix)
    weakref.finalize(app, shutil.rmtree, path, True)
    return path


def create_app(config=None):
    app = Flask(__name__)

    app.config["SQLALCHEMY_DATABASE_URI"] = LOCAL_DATABASE_URI
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    # Field crew sessions are lasting cookies (app/services/session_timeout.py); 8 hours, refreshed on use.
    from datetime import timedelta as _timedelta

    app.config["PERMANENT_SESSION_LIFETIME"] = _timedelta(hours=8)
    app.config["PLAN_UPLOAD_MAX_BYTES"] = 25 * 1024 * 1024
    app.config["HISTORICAL_UPLOAD_MAX_BYTES"] = 25 * 1024 * 1024
    app.config["HISTORICAL_UPLOAD_ZIP_MAX_UNCOMPRESSED"] = 80 * 1024 * 1024
    app.config["HISTORICAL_UPLOAD_ZIP_MAX_MEMBER"] = 40 * 1024 * 1024
    app.config["HISTORICAL_UPLOAD_ZIP_MAX_FILES"] = 200
    app.config["HISTORICAL_UPLOAD_ACTOR"] = "Joel Brayman"
    app.config["BRAND_LOGO_MAX_BYTES"] = 5 * 1024 * 1024
    app.config["BUILD_ORIGINAL_MAX_BYTES"] = 25 * 1024 * 1024
    app.config["DOCUMENT_MAX_BYTES"] = 25 * 1024 * 1024  # company documents (31 Oct 2026)

    if config:
        app.config.update(config)

    _apply_hosted_database(app)
    _apply_secret_key(app)
    _apply_hosted_session_cookies(app)
    _apply_logging(app)

    if app.config.get("TESTING"):
        app.config.setdefault("WTF_CSRF_ENABLED", False)

    if app.config.get("TESTING"):
        # Test apps that name no storage folder get their own temporary ones, so tests (and parallel test workers)
        # never share the repository's instance/ folder. Each folder is removed when its app is garbage-collected or
        # the process exits (faster gate, 2 Nov 2026: a full run used to leave ~30,000 calibai-* folders in /tmp).
        for key, prefix in _TESTING_TEMP_ROOTS:
            if not app.config.get(key):
                app.config[key] = _testing_temp_dir(app, prefix)
    app.config.setdefault("SIGNING_TOKEN_FAIL_LIMIT", 8)
    app.config.setdefault("SIGNING_TOKEN_FAIL_WINDOW_SECONDS", 900)
    app.config.setdefault("SIGNING_SOFFICE_PATH", None)
    app.config.setdefault("SIGNING_SOFFICE_TIMEOUT_SECONDS", 60)
    app.config.setdefault("SIGNING_DOCX_TO_PDF", None)
    app.config.setdefault(
        "TRANSACTIONAL_EMAIL_PROVIDER",
        os.environ.get("TRANSACTIONAL_EMAIL_PROVIDER") or "local",
    )
    app.config.setdefault("POSTMARK_SERVER_TOKEN", os.environ.get("POSTMARK_SERVER_TOKEN") or "")
    app.config.setdefault(
        "TRANSACTIONAL_FROM_EMAIL",
        os.environ.get("TRANSACTIONAL_FROM_EMAIL") or "noreply@localhost",
    )
    app.config.setdefault(
        "TRANSACTIONAL_FROM_NAME",
        os.environ.get("TRANSACTIONAL_FROM_NAME") or "CalibraytAI",
    )
    app.config.setdefault("TRANSACTIONAL_REPLY_TO", os.environ.get("TRANSACTIONAL_REPLY_TO") or "")
    app.config.setdefault(
        "TRANSACTIONAL_UAT_ALLOWLIST",
        os.environ.get("TRANSACTIONAL_UAT_ALLOWLIST") or "",
    )
    app.config.setdefault("PUBLIC_BASE_URL", os.environ.get("PUBLIC_BASE_URL") or "")
    app.config.setdefault("TRANSACTIONAL_EMAIL_TRANSPORT", None)
    app.config.setdefault("POSTMARK_HTTP_SEND", None)
    app.config.setdefault("PASSWORD_RESET_TOKEN_TTL_SECONDS", 3600)
    app.config.setdefault("PASSWORD_RESET_REQUEST_IP_LIMIT", 5)
    app.config.setdefault("PASSWORD_RESET_REQUEST_IP_WINDOW_SECONDS", 3600)
    app.config.setdefault("PASSWORD_RESET_REQUEST_EMAIL_LIMIT", 3)
    app.config.setdefault("PASSWORD_RESET_REQUEST_EMAIL_WINDOW_SECONDS", 3600)
    app.config.setdefault("PASSWORD_RESET_PRESENT_FAIL_LIMIT", 8)
    app.config.setdefault("PASSWORD_RESET_PRESENT_FAIL_WINDOW_SECONDS", 900)

    db.init_app(app)
    migrate.init_app(app, db)

    from app import models
    from app.services import contractor_cost_approval as _contractor_cost_approval  # noqa: F401
    from app.routes.assemblies import assemblies_bp
    from app.routes.clients import clients_bp
    from app.routes.cost_library import cost_library_bp
    from app.routes.costs_and_pricing import costs_and_pricing_bp
    from app.routes.estimates import estimates_bp
    from app.routes import calculation_mapping as calculation_mapping_routes  # noqa: F401
    from app.routes import calculation_mapping_trades as calculation_mapping_trade_routes  # noqa: F401
    from app.routes.main import main_bp
    from app.routes.help import help_bp
    from app.routes.cal_assistant import cal_bp
    from app.routes.projects import projects_bp
    from app.routes import project_scope as project_scope_routes  # noqa: F401
    from app.routes import package_controls as package_controls_routes  # noqa: F401
    from app.routes import project_baseline as project_baseline_routes  # noqa: F401
    from app.routes import project_setup as project_setup_routes  # noqa: F401
    from app.routes import project_construction as project_construction_routes  # noqa: F401
    from app.routes.punch_list import punch_list_bp
    from app.routes.warranty import warranty_bp
    from app.routes.final_walkthrough import final_walkthrough_bp
    from app.routes.walkthrough import walkthrough_bp
    from app.routes.proposal_templates import proposal_templates_bp
    from app.routes.proposals import proposals_bp
    from app.routes.historical_estimates import bp as historical_estimates_bp
    from app.routes.labour_engine import labour_engine_bp
    from app.routes.pricing_engine import pricing_engine_bp
    from app.routes.material_catalogue import material_catalogue_bp
    from app.project_controls import project_controls_bp
    from app.plan_intelligence import plan_intelligence_bp
    from app.routes.settings import settings_bp
    from app.routes.api_v1 import api_v1_bp
    from app.routes.build import build_bp
    from app.routes.field import field_bp
    from app.routes.supplier_package import supplier_package_bp
    from app.routes.deck_takeoff import deck_takeoff_bp
    from app.routes.construction_drawings import construction_drawings_bp
    from app.routes.approved_costs import approved_costs_bp
    from app.routes.estimate_labour import estimate_labour_bp
    from app.routes.scope_delivery import scope_delivery_bp
    from app.routes.estimate_quickbooks import estimate_quickbooks_bp
    from app.routes.sign import sign_bp
    from app.routes.proposal_link import proposal_link_bp
    from app.routes.co_review_link import co_review_link_bp
    from app.routes.supplier_pro_desk import supplier_pro_desk_bp
    from app.routes.supplier_quote_link import supplier_quote_link_bp
    from app.routes.quick_quote_link import quick_quote_link_bp
    from app.routes.supplier_portal import supplier_portal_bp
    from app.routes.supplier_office import supplier_office_bp
    from app.routes.signing import signing_office_bp
    from app.routes.work_structure import work_structure_bp
    from app.routes.time_entry import time_entry_bp
    from app.routes.payroll_time import payroll_time_bp
    from app.routes.schedule import schedule_bp
    from app.routes.calendar_feed import calendar_feed_bp
    from app.routes.organization_crew import organization_crew_bp
    from app.routes.people_access import people_access_bp
    from app.routes.getting_started import getting_started_bp
    from app.routes.workflow_map import workflow_map_bp
    from app.routes.accounting import accounting_bp
    from app.routes.data_import import data_import_bp
    from app.routes.service_work_orders import service_bp
    from app.routes.training import training_bp
    from app.routes.company_attention import company_attention_bp
    from app.routes.platform_companies import platform_companies_bp
    from app.routes.business_owner_assessment import decision_tools_bp
    from app.routes.useful_calculators import useful_calculators_bp
    from app.routes.calculators import calculators_bp
    from app.routes.guided_estimating import guided_bp
    from app.routes.supplier_economic_model import supplier_program_bp
    from app.routes.project_export_api import project_export_api_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(project_export_api_bp)
    app.register_blueprint(help_bp)
    app.register_blueprint(cal_bp)
    if (app.testing and app.config.get("TRAINING_ENVIRONMENT") is True
            and app.config.get("CALIBRAYTAI_HOSTED") == "0" and app.config.get("PILOT_UI_ENABLED") is True):
        from app.pilot_ui import pilot_bp
        app.register_blueprint(pilot_bp)
    app.register_blueprint(clients_bp)
    app.register_blueprint(projects_bp)
    app.register_blueprint(punch_list_bp)
    app.register_blueprint(warranty_bp)
    app.register_blueprint(final_walkthrough_bp)
    app.register_blueprint(walkthrough_bp)
    app.register_blueprint(cost_library_bp)
    app.register_blueprint(costs_and_pricing_bp)
    app.register_blueprint(assemblies_bp)
    app.register_blueprint(estimates_bp)
    app.register_blueprint(proposal_templates_bp)
    app.register_blueprint(proposals_bp)
    app.register_blueprint(historical_estimates_bp)
    app.register_blueprint(labour_engine_bp)
    app.register_blueprint(pricing_engine_bp)
    app.register_blueprint(material_catalogue_bp)
    app.register_blueprint(project_controls_bp)
    app.register_blueprint(plan_intelligence_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(api_v1_bp)
    app.register_blueprint(build_bp)
    app.register_blueprint(field_bp)
    app.register_blueprint(supplier_package_bp)
    app.register_blueprint(deck_takeoff_bp)
    app.register_blueprint(construction_drawings_bp)
    app.register_blueprint(approved_costs_bp)
    app.register_blueprint(estimate_labour_bp)
    app.register_blueprint(scope_delivery_bp)
    app.register_blueprint(estimate_quickbooks_bp)
    app.register_blueprint(sign_bp)
    app.register_blueprint(proposal_link_bp)
    app.register_blueprint(co_review_link_bp)
    app.register_blueprint(supplier_pro_desk_bp)
    app.register_blueprint(supplier_quote_link_bp)
    app.register_blueprint(quick_quote_link_bp)
    app.register_blueprint(supplier_portal_bp)
    app.register_blueprint(supplier_office_bp)
    app.register_blueprint(signing_office_bp)
    app.register_blueprint(work_structure_bp)
    app.register_blueprint(time_entry_bp)
    app.register_blueprint(payroll_time_bp)  # QuickBooks Time, banked hours, hours policy, Shop / Company Work
    app.register_blueprint(schedule_bp)
    app.register_blueprint(calendar_feed_bp)
    app.register_blueprint(organization_crew_bp)
    app.register_blueprint(people_access_bp)
    app.register_blueprint(getting_started_bp)
    app.register_blueprint(workflow_map_bp)
    app.register_blueprint(accounting_bp)
    app.register_blueprint(data_import_bp)
    app.register_blueprint(service_bp)
    app.register_blueprint(training_bp)
    app.register_blueprint(company_attention_bp)
    app.register_blueprint(platform_companies_bp)
    app.register_blueprint(decision_tools_bp)
    app.register_blueprint(calculators_bp)
    app.register_blueprint(useful_calculators_bp)
    app.register_blueprint(guided_bp)
    from app.routes.guided_tasks import guided_tasks_bp  # Guided Tasks (Task-First UX, Slice C, 1 Nov 2026)

    app.register_blueprint(guided_tasks_bp)
    from app.routes.wizards import wizards_bp

    app.register_blueprint(wizards_bp)
    from app.routes.site_plans import site_plans_bp

    app.register_blueprint(site_plans_bp)
    app.register_blueprint(supplier_program_bp)
    from app.routes.session_status import session_status_bp

    app.register_blueprint(session_status_bp)
    # Schedule-change text notices (Joel, 22 Oct 2026, mandatory V1): office, Field and Twilio pages, the
    # "flask sms" commands and the background sender (app/services/crew_notices.py).
    from app.routes.sms_notifications import sms_notifications_bp
    from app.routes.email_webhooks import email_webhooks_bp
    from app.routes.identity_api import identity_api_bp
    from app.cli.sms import sms_cli
    from app.services.crew_notices import start_sweeper

    app.register_blueprint(sms_notifications_bp)
    app.register_blueprint(email_webhooks_bp)
    app.register_blueprint(identity_api_bp)
    app.cli.add_command(sms_cli)
    start_sweeper(app)
    # The Magnificent Seven everyday operations (25 Oct 2026): office working screens, end-of-day reminders and
    # QuickBooks Online receipt transfers ("flask reminders send-due", "flask quickbooks-online send-waiting").
    from app.routes.operations import operations_bp
    from app.cli.operations import co_review_cli, co_signing_cli, quickbooks_online_cli, reminders_cli

    app.register_blueprint(operations_bp)
    app.cli.add_command(reminders_cli)
    app.cli.add_command(co_signing_cli)
    app.cli.add_command(co_review_cli)
    from app.services.change_order_review import start_reminder_sweeper

    start_reminder_sweeper(app)
    app.cli.add_command(quickbooks_online_cli)
    # Sign-in reliability (26 Oct 2026): "flask email status" and "flask email test-delivery --to ...".
    from app.cli.email_delivery import email_cli
    from app.cli.identity import identity_cli

    app.cli.add_command(email_cli)
    app.cli.add_command(identity_cli)
    # Company documents and the equipment register (RDIMS, 31 Oct 2026): "flask documents connect-existing | reindex".
    from app.routes.documents import documents_bp
    from app.routes.equipment import equipment_bp
    from app.cli.documents import documents_cli

    app.register_blueprint(documents_bp)
    app.register_blueprint(equipment_bp)
    app.cli.add_command(documents_cli)

    @app.route("/field-sw.js")
    def field_service_worker():
        response = send_from_directory(app.static_folder, "field-sw.js")
        response.headers["Cache-Control"] = "no-cache"
        response.headers["Service-Worker-Allowed"] = "/"
        return response

    @app.route("/favicon.ico")
    def favicon():
        # Safari requests this while showing a /sign PDF. It must not 302 to office login.
        return send_from_directory(
            os.path.join(app.static_folder, "branding"),
            "calibraytai-app-icon-32.png",
            mimetype="image/png",
        )

    _register_office_auth(app)

    from app.shell import register_shell_context

    register_shell_context(app)

    return app
