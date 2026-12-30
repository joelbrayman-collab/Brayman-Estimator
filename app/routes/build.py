"""Office BUILD Field Observation routes (FG-020).

Desktop HTML calls the authoritative BUILD service. Does not own Change Orders
and does not implement Field Web capture chrome.
"""

import json
import re
import uuid

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from flask_login import current_user

from app import db
from app.models.project import Project
from app.services.local_time import local_input_to_utc
from app.services.construction_model_entry import current_revision_for_project
from app.services.project_drawing_requirement import derive_drawing_state
from app.services.project_work_package import project_plans
from app.services.build import (
    BuildConflictError,
    BuildNotFoundError,
    BuildServiceError,
    confirm_derived_candidate,
    create_event_with_text,
    get_derived_candidate,
    get_field_event,
    get_original,
    list_derived_candidates,
    list_originals,
    open_original_file,
    reject_derived_candidate,
    successor_event,
    supersede_event,
)
from app.services.build_rendition import open_display_rendition
from app.services.build_storage import (
    audio_is_browser_playable,
    image_is_browser_displayable,
)
from app.services.direct_cost_actuals import (
    DirectCostActualConflictError,
    DirectCostActualError,
    DirectCostActualNotFoundError,
    create_direct_cost_actual,
    get_direct_cost_actual,
    supersede_direct_cost_actual,
)
from app.services.organizations import get_current_organization_id
from app.services.project_hub import assemble_project_hub
from app.services.project_final_walkthrough import hub_walkthrough_template_vars
from app.services.project_operating_lifecycle import hub_operating_template_vars
from app.services.project_punch_list import hub_punch_list_template_vars

build_bp = Blueprint("build", __name__)


def _project(project_id: int) -> Project:
    org_id = get_current_organization_id()
    return Project.query.filter_by(
        id=project_id,
        organization_id=org_id,
    ).first_or_404()


def _event(project: Project, event_id: int):
    event = get_field_event(project.organization_id, project.id, event_id)
    if event is None:
        abort(404)
    return event


def _handle_service_error(exc: BuildServiceError):
    if isinstance(exc, BuildNotFoundError):
        abort(404)
    if isinstance(exc, BuildConflictError):
        flash(str(exc), "error")
        return "conflict"
    message = {
        "occurred_at is not a valid datetime.": "Enter a valid date and time or leave it blank.",
        "Text observation content is required.": "Enter a site note before saving.",
    }.get(str(exc), str(exc))
    flash(message, "error")
    return "invalid"


def _actuals_form():
    return {
        "cost_class": (request.form.get("cost_class") or "").strip(),
        "amount": (request.form.get("amount") or "").strip(),
        "incurred_on": (request.form.get("incurred_on") or "").strip(),
        "note": (request.form.get("note") or "").strip(),
    }


def _hub_monitor_redirect(project):
    return redirect(
        url_for("projects.view_project", id=project.id) + "#hub-monitor"
    )


def _hub_record_template_vars(project, org_id):
    from app.routes.projects import hub_record_template_vars

    return hub_record_template_vars(project, org_id)


def _render_hub_with_actuals_form(project, form, *, supersede_actual_id=None, status=400):
    org_id = get_current_organization_id()
    hub = assemble_project_hub(project, org_id)
    drawing_state = derive_drawing_state(
        project.drawing_requirement,
        bool(project_plans(org_id, project.id)),
    )
    from app.routes.projects import project_task_screen_vars

    operating = hub_operating_template_vars(project, org_id, current_user)
    walkthrough = hub_walkthrough_template_vars(project, org_id, current_user)
    records = _hub_record_template_vars(project, org_id)
    return (
        render_template(
            "projects/detail.html",
            project=project,
            hub=hub,
            drawing_state=drawing_state,
            estimates=hub["estimates"],
            proposals=hub["proposals"],
            change_orders=hub["change_orders"],
            actuals_form=form,
            supersede_actual_id=supersede_actual_id,
            construction_revision=current_revision_for_project(
                organization_id=org_id,
                project_id=project.id,
            ),
            # Task-First UX (31 Oct 2026): the same Task Screen as the Project page, with Money open at the form.
            open_section="ts-money",
            **operating,
            **hub_punch_list_template_vars(project, org_id, current_user),
            **walkthrough,
            **records,
            **project_task_screen_vars(project, org_id, hub=hub, records=records, operating=operating,
                                       walkthrough=walkthrough, drawing_state=drawing_state),
        ),
        status,
    )


def _handle_actual_error(exc, project, form, *, supersede_actual_id=None):
    if isinstance(exc, DirectCostActualNotFoundError):
        abort(404)
    if isinstance(exc, DirectCostActualConflictError):
        flash(str(exc), "error")
        return _render_hub_with_actuals_form(
            project, form, supersede_actual_id=supersede_actual_id, status=409
        )
    flash(str(exc), "error")
    return _render_hub_with_actuals_form(
        project, form, supersede_actual_id=supersede_actual_id, status=400
    )


ACTUAL_REPLAY_SECONDS = 30
_TOKEN_OK = re.compile(r"^[0-9a-f]{32}$")


@build_bp.app_context_processor
def _entry_form_identity():
    """Every rendering of an actual-cost form carries its own one-time identity (no schema: it is kept in provenance)."""
    return {"new_entry_token": lambda: uuid.uuid4().hex}


def _entry_token():
    token = (request.form.get("entry_token") or "").strip().lower()
    return f"form:{token}" if _TOKEN_OK.match(token) else None


def _row_for_token(project, token):
    from app.models import ProjectDirectCostActual

    return ProjectDirectCostActual.query.filter_by(
        organization_id=project.organization_id, project_id=project.id, provenance=token).first()


def _recent_identical_actual(project, form):
    """The same person's identical, uncorrected entry made within the last 30 seconds (a repeated press), else None."""
    from datetime import datetime, timedelta

    from app.models import ProjectDirectCostActual
    from app.services.direct_cost_actuals import _normalize_cost_class, parse_amount, parse_incurred_on

    try:
        amount, day = parse_amount(form["amount"]), parse_incurred_on(form["incurred_on"])
        cost_class = _normalize_cost_class(form["cost_class"])
    except DirectCostActualError:
        return None  # a bad entry is refused with its own message by the create call
    cutoff = datetime.utcnow() - timedelta(seconds=ACTUAL_REPLAY_SECONDS)
    return (ProjectDirectCostActual.query.filter(
        ProjectDirectCostActual.organization_id == project.organization_id, ProjectDirectCostActual.project_id == project.id,
        ProjectDirectCostActual.user_id == getattr(current_user, "id", None), ProjectDirectCostActual.supersedes_id.is_(None),
        ProjectDirectCostActual.cost_class == cost_class, ProjectDirectCostActual.amount == amount,
        ProjectDirectCostActual.incurred_on == day, ProjectDirectCostActual.created_at >= cutoff,
        ProjectDirectCostActual.note == ((form["note"] or "").strip() or None)).first())


def _same_note_already_recorded(project, form):
    """A live entry with the same class, amount, date and a non-empty note: the same invoice entered twice."""
    from app.models import ProjectDirectCostActual
    from app.services.direct_cost_actuals import (_normalize_cost_class, is_active_actual, parse_amount,
                                                  parse_incurred_on)

    note = (form["note"] or "").strip()
    if not note:
        return False
    try:
        cost_class, amount, day = (_normalize_cost_class(form["cost_class"]), parse_amount(form["amount"]),
                                   parse_incurred_on(form["incurred_on"]))
    except DirectCostActualError:
        return False
    rows = ProjectDirectCostActual.query.filter_by(
        organization_id=project.organization_id, project_id=project.id, cost_class=cost_class, amount=amount,
        incurred_on=day, note=note).all()
    return any(is_active_actual(r) for r in rows)


@build_bp.route("/projects/<int:project_id>/direct-cost-actuals", methods=["POST"])
def create_project_direct_cost_actual(project_id):
    from app.services.financial_access import require_project_economics

    require_project_economics()  # FG-042 S2b: recording and reading project cost needs the economics permission
    project = _project(project_id)
    form = _actuals_form()
    from app.services.company_claim import claim_company

    claim_company(project.organization_id)  # simultaneous presses: the second waits here, then sees the first one's row
    try:
        token = _entry_token()
        # With a form identity, only that exact form is a repeat (any age); distinct forms are distinct purchases.
        twin = _row_for_token(project, token) if token else _recent_identical_actual(project, form)
        if twin is not None:
            # A double tap, or a second tab pressing Save moments later, is the first press: nothing is added twice.
            db.session.rollback()  # releases the claim
            flash("That actual cost was already recorded a moment ago. Nothing was added twice.", "success")
            return _hub_monitor_redirect(project)
        if _same_note_already_recorded(project, form):
            raise DirectCostActualConflictError(
                "An actual cost with the same class, amount, date and note is already recorded. If this is a second, "
                "separate purchase, change the note so the two can be told apart (for example the invoice number). "
                "Nothing was recorded.")
        create_direct_cost_actual(
            project,
            cost_class=form["cost_class"],
            amount=form["amount"],
            incurred_on=form["incurred_on"],
            note=form["note"] or None,
            provenance=token,
        )
    except DirectCostActualError as exc:
        db.session.rollback()
        return _handle_actual_error(exc, project, form)
    flash("Actual cost recorded.", "success")
    return _hub_monitor_redirect(project)


@build_bp.route(
    "/projects/<int:project_id>/direct-cost-actuals/<int:actual_id>/supersede",
    methods=["POST"],
)
def supersede_project_direct_cost_actual(project_id, actual_id):
    from app.services.financial_access import require_project_economics

    require_project_economics()
    project = _project(project_id)
    form = _actuals_form()
    from app.services.company_claim import claim_company

    claim_company(project.organization_id)  # read the entry and its correction only after any simultaneous press has finished
    prior = get_direct_cost_actual(project.organization_id, project.id, actual_id)
    token = _entry_token()
    try:
        if prior is None:
            raise DirectCostActualNotFoundError("Actual-cost entry was not found.")
        if token and _row_for_token(project, token) is not None:
            db.session.rollback()
            flash("That correction was already recorded. Nothing was added twice.", "success")
            return _hub_monitor_redirect(project)
        supersede_direct_cost_actual(
            prior,
            project=project,
            cost_class=form["cost_class"],
            amount=form["amount"],
            incurred_on=form["incurred_on"],
            note=form["note"] or None,
            provenance=token,
        )
    except DirectCostActualError as exc:
        db.session.rollback()
        return _handle_actual_error(
            exc, project, form, supersede_actual_id=actual_id
        )
    flash("Correction recorded. The prior actual-cost entry remains visible.", "success")
    return _hub_monitor_redirect(project)


@build_bp.route("/projects/<int:project_id>/field-events/new", methods=["GET", "POST"])
def new_field_event(project_id):
    project = _project(project_id)
    form = {
        "text": (request.form.get("text") or "").strip() if request.method == "POST" else "",
        "occurred_at": (request.form.get("occurred_at") or "").strip()
        if request.method == "POST"
        else "",
    }
    if request.method == "POST":
        occurred = local_input_to_utc(form["occurred_at"])
        try:
            event = create_event_with_text(
                project,
                form["text"],
                occurred_at=occurred,
            )
        except BuildServiceError as exc:
            _handle_service_error(exc)
            return render_template(
                "build/event_form.html",
                project=project,
                form=form,
            )
        flash("Field observation saved.", "success")
        return redirect(
            url_for("build.view_field_event", project_id=project.id, event_id=event.id)
        )
    return render_template("build/event_form.html", project=project, form=form)


@build_bp.route("/projects/<int:project_id>/field-events/<int:event_id>")
def view_field_event(project_id, event_id):
    project = _project(project_id)
    event = _event(project, event_id)
    originals = [
        _original_view(project, event, original) for original in list_originals(event)
    ]
    return render_template(
        "build/event_detail.html",
        project=project,
        event=event,
        successor=successor_event(event),
        originals=originals,
        derived=[(item, json.loads(item.payload_json)) for item in list_derived_candidates(event)],
    )


@build_bp.route(
    "/projects/<int:project_id>/field-events/<int:event_id>/supersede",
    methods=["POST"],
)
def supersede_field_event(project_id, event_id):
    project = _project(project_id)
    event = _event(project, event_id)
    text = (request.form.get("text") or "").strip()
    occurred = local_input_to_utc(request.form.get("occurred_at"))
    try:
        correction = supersede_event(event, text=text, occurred_at=occurred)
    except BuildServiceError as exc:
        db.session.rollback()
        if _handle_service_error(exc) == "conflict":
            return redirect(url_for("build.view_field_event", project_id=project.id, event_id=event.id))
        return view_field_event(project.id, event.id)
    flash("Correction recorded. The prior observation remains visible.", "success")
    return redirect(
        url_for(
            "build.view_field_event",
            project_id=project.id,
            event_id=correction.id,
        )
    )


@build_bp.route(
    "/projects/<int:project_id>/field-events/<int:event_id>/derived/<int:candidate_id>/confirm",
    methods=["POST"],
)
def confirm_candidate(project_id, event_id, candidate_id):
    project = _project(project_id)
    event = _event(project, event_id)
    candidate = get_derived_candidate(event, candidate_id)
    if candidate is None:
        abort(404)
    try:
        confirm_derived_candidate(candidate)
    except BuildServiceError as exc:
        _handle_service_error(exc)
        return redirect(
            url_for("build.view_field_event", project_id=project.id, event_id=event.id)
        )
    flash("Suggestion confirmed. Your estimate and prices are unchanged.", "success")
    return redirect(
        url_for("build.view_field_event", project_id=project.id, event_id=event.id)
    )


@build_bp.route(
    "/projects/<int:project_id>/field-events/<int:event_id>/derived/<int:candidate_id>/reject",
    methods=["POST"],
)
def reject_candidate(project_id, event_id, candidate_id):
    project = _project(project_id)
    event = _event(project, event_id)
    candidate = get_derived_candidate(event, candidate_id)
    if candidate is None:
        abort(404)
    try:
        reject_derived_candidate(candidate)
    except BuildServiceError as exc:
        _handle_service_error(exc)
        return redirect(
            url_for("build.view_field_event", project_id=project.id, event_id=event.id)
        )
    flash("Suggestion rejected. Your estimate and prices are unchanged.", "success")
    return redirect(
        url_for("build.view_field_event", project_id=project.id, event_id=event.id)
    )


@build_bp.route(
    "/projects/<int:project_id>/field-events/<int:event_id>/originals/<int:original_id>"
)
def original_content(project_id, event_id, original_id):
    project = _project(project_id)
    event = _event(project, event_id)
    original = get_original(event, original_id)
    if original is None or original.kind == "text":
        abort(404)
    try:
        path = open_original_file(original)
    except BuildServiceError:
        abort(404)
    if path is None:
        abort(404)
    as_attachment = str(request.args.get("download") or "") == "1"
    download_name = original.original_filename or path.name
    response = send_file(
        path,
        mimetype=original.mime_type,
        as_attachment=as_attachment,
        download_name=download_name,
        max_age=0,
    )
    response.headers["Cache-Control"] = "private, no-store"
    return response


@build_bp.route(
    "/projects/<int:project_id>/field-events/<int:event_id>/originals/<int:original_id>/display"
)
def original_display(project_id, event_id, original_id):
    project = _project(project_id)
    event = _event(project, event_id)
    original = get_original(event, original_id)
    if original is None or original.kind != "image":
        abort(404)
    path = open_display_rendition(original)
    if path is None or not path.is_file():
        abort(404)
    response = send_file(
        path,
        mimetype="image/jpeg",
        as_attachment=False,
        download_name="display.jpg",
        max_age=0,
    )
    response.headers["Cache-Control"] = "private, no-store"
    return response


def _original_view(project, event, original):
    content_url = url_for(
        "build.original_content",
        project_id=project.id,
        event_id=event.id,
        original_id=original.id,
    )
    display_path = None
    if original.kind == "image" and not image_is_browser_displayable(original.mime_type):
        display_path = open_display_rendition(original)
    display_url = None
    if display_path is not None:
        display_url = url_for(
            "build.original_display",
            project_id=project.id,
            event_id=event.id,
            original_id=original.id,
        )
    return {
        "original": original,
        "browser_image": image_is_browser_displayable(original.mime_type),
        "browser_audio": audio_is_browser_playable(original.mime_type),
        "content_url": content_url,
        "download_url": content_url + "?download=1",
        "display_url": display_url,
    }
