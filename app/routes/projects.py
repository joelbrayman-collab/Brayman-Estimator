import logging
import math
from io import BytesIO

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, url_for
from flask_login import current_user

from app.services.local_time import local_today
from app import db
from app.models import Client, Project
from app.models.permit_intelligence import ADVISORY_AUTHORITY_LANGUAGE
from app.models.project import (
    DEFAULT_PERMIT_CONTEXT_CLASS,
    OPERATING_STATE_ACTIVE,
    OPERATING_STATE_CLOSED,
    PERMIT_CONTEXT_CLASSES,
)
from app.presentation import contractor_copy
from app.presentation.workflow_documents import workflow_document_groups
from app.services.commercial_context import (
    DELIVERY_MODELS,
    ESTIMATE_STAGES,
    EXECUTION_RISKS,
    PRICING_POSTURES,
    PROJECT_TYPES,
    SCHEDULE_CONDITIONS,
    SITE_CONDITIONS,
    CommercialContextValidationError,
    create_initial_commercial_context,
    update_commercial_context,
)
from app.services.auth import current_actor_display_name, form_actor
from app.services.project_identity import ProjectIdentityError
from app.services.instance_authority import require_instance_owner_or_system_administrator
from app.services.construction_model_entry import current_revision_for_project
from app.services.organizations import get_current_organization_id
from app.services.project_operating_lifecycle import (
    ProjectLifecycleError,
    ProjectLifecycleUnauthorizedError,
    close_basis,
    close_project,
    lifecycle_cycle,
    hub_operating_template_vars,
    reopen_project,
)
from app.services.project_final_walkthrough import hub_walkthrough_template_vars
from app.services.project_punch_list import (
    hub_punch_list_template_vars,
    list_open_punch_list_items,
)
from app.services.project_client import ProjectClientError, correct_project_client
from app.services.project_drawing_requirement import (
    DRAWING_STATE_PRESENT,
    DRAWING_STATE_REQUIRED_MISSING,
    ProjectDrawingRequirementError,
    derive_drawing_state,
    set_project_drawing_requirement,
)
from app.services.project_work_package import project_plans
from app.services.permit_foundation import (
    PermitFoundationError,
    establish_project_location_and_profile,
    location_payload_from_form,
)
from app.services.permit_intelligence import (
    PermitIntelligenceError,
    assemble_permit_intelligence_state,
    current_analysis,
    record_project_permit_fact,
    run_permit_analysis as execute_permit_analysis,
)
from app.services.permit_report_pdf import generate_permit_report_pdf
from app.services.project_hub import assemble_project_hub
from app.services.shared_api import list_closed_projects, list_current_operating_projects

projects_bp = Blueprint("projects", __name__, url_prefix="/projects")


def _context_options():
    return {
        "project_types": PROJECT_TYPES,
        "pricing_postures": PRICING_POSTURES,
        "execution_risks": EXECUTION_RISKS,
        "schedule_conditions": SCHEDULE_CONDITIONS,
        "site_conditions": SITE_CONDITIONS,
        "estimate_stages": ESTIMATE_STAGES,
        "delivery_models": DELIVERY_MODELS,
        "permit_context_classes": PERMIT_CONTEXT_CLASSES,
        "default_permit_context_class": DEFAULT_PERMIT_CONTEXT_CLASS,
    }


@projects_bp.route("/")
def list_projects():
    org_id = get_current_organization_id()
    from app.services.project_register import (
        normalize_register_view,
        projects_for_register_tab,
        register_tab_counts,
        filter_by_stage,
        sort_projects,
    )

    list_view = normalize_register_view(request.args.get("view"))
    projects = projects_for_register_tab(org_id, list_view)
    tab_counts = register_tab_counts(org_id)
    stage_filter = (request.args.get("stage") or "").strip()
    projects = filter_by_stage(projects, stage_filter)
    sort_key = (request.args.get("sort") or "name").strip().lower()
    sort_dir = (request.args.get("dir") or "asc").strip().lower()
    projects = sort_projects(projects, sort_key, sort_dir)
    closed_like = list_view in ("closed", "completed")
    empty_title = (
        contractor_copy.PROJECT_LIST_CLOSED_EMPTY
        if closed_like
        else contractor_copy.PROJECT_LIST_CURRENT_EMPTY
    )
    empty_help = (
        "Closed Projects stay available from this list and from the Project Hub."
        if closed_like
        else "Create a client first, then create the first construction project."
    )
    query = " ".join((request.args.get("q") or "").split())[:120]
    if query:
        from app.services.cal_find import _project_haystack

        words = query.lower().split()
        projects = [p for p in projects if all(w in _project_haystack(p) for w in words)]
    next_steps = {}
    if projects:
        from app.services.project_next_step import next_step

        for project in projects[:60]:
            try:
                next_steps[project.id] = (next_step(project, org_id) or {}).get("title") or ""
            except Exception:
                if current_app.testing:
                    raise
                logging.getLogger(__name__).exception("next step could not be read for a job in the register")
    from app.services.project_stage import PROJECT_STAGES

    return render_template(
        "projects/list.html",
        projects=projects,
        next_steps=next_steps,
        search_query=query,
        list_view=list_view,
        tab_counts=tab_counts,
        stage_filter=stage_filter or "all",
        stage_options=PROJECT_STAGES,
        sort_key=sort_key,
        sort_dir=sort_dir,
        current_count=tab_counts.get("active", 0) + tab_counts.get("prospective", 0),
        closed_count=tab_counts.get("completed", 0),
        empty_title=empty_title,
        empty_help=empty_help,
        breadcrumb_items=[{"label": "Projects", "url": None}],
    )


@projects_bp.before_app_request
def _shop_and_company_work_is_not_a_job():
    """Every /projects/<id>/... page (hub, estimates, proposals, contract, change orders, supplier requests…)
    treats the internal Shop / Company Work record as what it is: not a customer job. Its office page is
    /time/company; crew use Shop / Company Work on Field (Joel, 22 Oct 2026)."""
    rule = getattr(request.url_rule, "rule", "") or ""
    if not rule.startswith("/projects/<"):
        return None
    args = request.view_args or {}
    pid = args.get("id", args.get("project_id"))
    if pid is None:
        return None
    from app.services.time_entry import company_time_project_number

    try:
        org_id = get_current_organization_id()
    except Exception:  # noqa: BLE001 - no organization: the page's own checks answer
        return None
    if Project.query.filter_by(id=pid, organization_id=org_id,
                               project_number=company_time_project_number(org_id)).first() is not None:
        return redirect(url_for("payroll_time.company_work"))
    return None


@projects_bp.route("/<int:id>")
def view_project(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    from app.services.project_stage import sync_started_work_stage

    sync_started_work_stage(project)  # the first scheduled work has started: the job is in progress
    hub = assemble_project_hub(project, org_id)
    drawing_state = derive_drawing_state(
        project.drawing_requirement,
        bool(project_plans(org_id, project.id)),
    )
    operating = hub_operating_template_vars(project, org_id, current_user)
    closeout = hub_punch_list_template_vars(project, org_id, current_user)
    walkthrough = hub_walkthrough_template_vars(project, org_id, current_user)
    from flask import session as _session
    from app.services.project_final_walkthrough import current_copy_link

    walkthrough["walkthrough_copy_url"] = current_copy_link(project, org_id, _session)
    if walkthrough["walkthrough_copy_url"] is None and _session.get("walkthrough_invitation_project_id") == project.id:
        for _key in ("walkthrough_invitation_id", "walkthrough_invitation_url", "walkthrough_invitation_project_id"):
            _session.pop(_key, None)
    records = hub_record_template_vars(project, org_id)
    task = project_task_screen_vars(project, org_id, hub=hub, records=records, operating=operating,
                                    walkthrough=walkthrough, drawing_state=drawing_state)
    return render_template(
        "projects/detail.html",
        project=project,
        hub=hub,
        drawing_state=drawing_state,
        estimates=hub["estimates"],
        proposals=hub["proposals"],
        change_orders=hub["change_orders"],
        breadcrumb_items=[
            {"label": "Projects", "url": url_for("projects.list_projects")},
            {"label": project.client.name if project.client else "Client", "url": None},
            {"label": "Project Home", "url": None},
        ],
        construction_revision=current_revision_for_project(
            organization_id=org_id,
            project_id=project.id,
        ),
        **operating,
        **closeout,
        **walkthrough,
        **records,
        **task,
    )


def project_task_screen_vars(project, organization_id, *, hub, records, operating, walkthrough, drawing_state) -> dict:
    """The Project page as a Task Screen (Task-First UX, 31 Oct 2026): the one Next step from the job's real state,
    "What Calibrayt already knows", this job's attention items and the Documents slot. Read only."""
    from flask import current_app

    from app.services.clients import missing_information
    from app.services.needs_attention import assemble
    from app.services.project_next_step import known_facts, next_step

    attention = assemble(organization_id, current_user, project_id=project.id)
    items = attention.get("items") or []
    latest = walkthrough.get("walkthrough_latest_invitation")
    answered = bool(latest is not None and latest.status == "RESPONDED" and not walkthrough.get("walkthrough_pending_items"))
    closed = operating.get("project_is_closed", False)
    step = next_step(project, organization_id, guided_summary=records.get("guided_summary"),
                     hub_contracts=records.get("hub_contracts") or (), purchase_orders=records.get("purchase_orders") or (),
                     attention_items=items, can_close=operating.get("can_manage_operating_lifecycle", False),
                     is_closed=closed, open_closeout_items=walkthrough.get("walkthrough_open_punch_list_count") or 0,
                     walkthrough_answered=answered)
    missing = missing_information(project.client) if (project.client is not None and not closed) else []
    facts = known_facts(project, job_address=records.get("job_address") or "", customer_missing=missing,
                        drawing_state=drawing_state, guided_summary=records.get("guided_summary"),
                        hub_contracts=records.get("hub_contracts") or (),
                        purchase_orders=records.get("purchase_orders") or (), schedule=hub.get("schedule"))
    documents_endpoint = "documents.project_documents"
    # The Next step is the one primary action: the same task is not offered a second time in this job's list.
    items = [i for i in items if not step.get("url") or i.get("href") != step["url"]]
    from app.services.project_health import assemble_project_health

    try:
        health = assemble_project_health(project, organization_id)
    except Exception:  # the health bars never stop the project home from opening
        health = None
    overview = None
    if health is not None:
        try:
            from app.services.project_overview import assemble_project_overview

            overview = assemble_project_overview(project, organization_id, health, health.get("revenue"))
        except Exception:  # the at-a-glance facts never stop the project home from opening
            overview = None
    try:
        from app.services.project_progress import assemble_progress

        from app.services.financial_access import can_view_project_economics

        progress = assemble_progress(project, organization_id, health, overview,
                                     economics_visible=can_view_project_economics(current_user, organization_id))
    except Exception:  # the progress bars never stop the project home from opening
        progress = None
    documents_url = (url_for(documents_endpoint, project_id=project.id)
                     if documents_endpoint in current_app.view_functions else None)
    try:
        from app.services.documents.access import office_scope
        from app.services.project_documents_list import project_documents_list

        _scope = office_scope(current_user, organization_id)
        project_docs = project_documents_list(_scope, organization_id, project.id) if _scope is not None else []
    except Exception:  # the document chart never stops the project home from opening
        project_docs = []
    return {
        "project_document_list": project_docs,
        "project_progress": progress,
        "project_actions": {
            "documents_url": documents_url,
            "spreadsheet_url": url_for("documents.spreadsheet_pick", project_id=project.id) if documents_url else None,
            "calendar_url": url_for("schedule.company", project_id=project.id),
        },
        "project_overview": overview,
        "project_health": health,
        "next_step": step,
        "project_facts": facts,
        "project_attention": items,
        # Documents (the Documents feature, another branch): linked once its endpoint is registered.
        "project_documents_url": (url_for(documents_endpoint, project_id=project.id)
                                  if documents_endpoint in current_app.view_functions else None),
    }


def hub_record_template_vars(project, organization_id: str) -> dict:
    """Read-only facts the Project page shows from records kept on other pages: the job address,
    the generated contracts with their signing status, and the job's purchase orders."""
    from app.services.contract_generation import _location_address
    from app.services.supplier_hub import project_purchase_orders

    return {
        # The free-text address, else the structured job location (as the contract and the PO do).
        "job_address": (project.address or "").strip() or _location_address(project),
        "hub_contracts": _hub_contracts(project.id, organization_id),
        "purchase_orders": project_purchase_orders(organization_id=organization_id, project_id=project.id),
        "project_calculations": _project_calculations(project.id, organization_id),
        "guided_summary": _guided_summary(project.id, organization_id),
        "field_ops": _field_operations(project.id, organization_id),
    }


def _field_operations(project_id: int, organization_id: str) -> dict:
    """The job's Receipts, material requests, extra work, deliveries and job updates from Field (Magnificent
    Seven, 25 Oct 2026), and their history. Read only here; each row opens its working screen."""
    from app.services import delivery_confirmations as D
    from app.services import extra_work_reports as EW
    from app.services import material_requests as M
    from app.services import receipts as R
    from app.services.daily_summaries import project_summaries
    from app.services.field_operations import project_history

    return {
        "receipts": R.project_receipts(organization_id, project_id),
        "materials": M.office_list(organization_id, project_id=project_id),
        "material_label": M.status_label,
        "extra_work": EW.office_list(organization_id, project_id=project_id),
        "extra_label": EW.outcome_label,
        "deliveries": D.recent(organization_id, project_id=project_id, limit=20),
        "job_updates": project_summaries(organization_id, project_id, limit=15),
        "history": project_history(organization_id, project_id, limit=40),
    }


def _guided_summary(project_id: int, organization_id: str):
    """The project's guided estimate, for the Project page (read only)."""
    from app.services.guided_estimating import get_guided, workflow_view

    from app.services import selected_work as W

    guided = get_guided(organization_id, project_id)
    if guided is None:
        return None
    if W.is_selected_work(guided):
        items = W.work_items(guided)
        done, total = W.progress(guided)
        return {"guided": guided, "selected": True, "names": [row.display_name for row in items],
                "done": done, "included": total}
    if guided.scope_status != "FINALIZED":
        return {"guided": guided, "selected": False, "done": 0, "included": 0}
    view = workflow_view(guided)
    return {"guided": guided, "selected": False, "done": view["done"], "included": view["included"]}


def _project_calculations(project_id: int, organization_id: str):
    """Calculator results linked to this project, newest first (read only)."""
    from app.models.project_calculation import ProjectCalculation

    return (ProjectCalculation.query.filter_by(project_id=project_id, organization_id=organization_id)
            .order_by(ProjectCalculation.created_at.desc(), ProjectCalculation.id.desc()).all())


def _hub_contracts(project_id: int, organization_id: str) -> list[dict]:
    """Generated contracts and their signing status, for the Project page (read only).

    The Contract page stays where a contract is generated, sent and countersigned."""
    from app.models.project_contract import GeneratedProjectContract
    from app.services.signing import overlay_for_contract

    rows = (GeneratedProjectContract.query.filter_by(project_id=project_id, organization_id=organization_id)
            .order_by(GeneratedProjectContract.generated_at.desc(), GeneratedProjectContract.id.desc()).all())
    contracts = []
    for row in rows:
        overlay = overlay_for_contract(row.id, organization_id)
        if overlay.request_status == "EXECUTED":
            label = "Signed — executed"
        elif overlay.request_status:
            label = overlay.hub_label
        else:
            label = "Generated — not signed"
        contracts.append({"number": row.contract_number, "label": label})
    return contracts


@projects_bp.route("/<int:id>/client-project-number", methods=["POST"])
def update_client_project_number(id):
    """Client Project # (Joel, 30 Oct 2026): office users set or correct the client's own job number; recorded."""
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    from app.services.project_identity import set_client_project_number

    try:
        done = set_client_project_number(project, request.form.get("client_project_number", ""),
                                         actor=current_actor_display_name(), user_id=getattr(current_user, "id", None),
                                         reason=request.form.get("reason", ""))
        db.session.commit()
    except ProjectIdentityError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for("projects.view_project", id=project.id))
    if not done["changed"]:
        flash("Client Project # unchanged.", "success")
    else:
        flash(f"Client Project # {'saved: ' + project.client_project_number if project.client_project_number else 'cleared'}.",
              "success")
        if done["duplicates"]:
            flash("Note: this client already has a project with the same Client Project # "
                  f"({', '.join(p.project_number or p.name for p in done['duplicates'])}). Check it is not the same job.",
                  "warning")
    return redirect(url_for("projects.view_project", id=project.id))


@projects_bp.route("/<int:id>/print.pdf")
def print_project(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    from app.services.desk_print import render_fact_sheet

    payload = render_fact_sheet(
        project.name,
        [
            (
                "Project",
                [
                    project.name,
                    project.project_number or "No project number",
                    *([f"Client Project # {project.client_project_number}"] if project.client_project_number else []),
                    project.client.name,
                ],
            )
        ],
    )
    return send_file(
        BytesIO(payload),
        mimetype="application/pdf",
        as_attachment=False,
        download_name=f"project-{project.id}.pdf",
    )


@projects_bp.route("/<int:id>/drawing-requirement", methods=["POST"])
def set_project_drawing_requirement_choice(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    try:
        set_project_drawing_requirement(
            organization_id=org_id,
            project_id=project.id,
            requirement=request.form.get("drawing_requirement", ""),
        )
    except ProjectDrawingRequirementError as exc:
        flash(str(exc), "error")
        return redirect(url_for("projects.view_project", id=project.id))
    drawing_state = derive_drawing_state(
        project.drawing_requirement,
        bool(project_plans(org_id, project.id)),
    )
    if drawing_state == DRAWING_STATE_REQUIRED_MISSING:
        flash("Drawings are required. None are on this project yet.", "success")
        return redirect(
            url_for("plan_intelligence.list_plans", project_id=project.id)
        )
    if drawing_state == DRAWING_STATE_PRESENT:
        flash(
            "The drawing choice is recorded. Current drawings stay on the project.",
            "success",
        )
    else:
        flash(
            "Drawings are not required for this project. No drawing was added.",
            "success",
        )
    return redirect(url_for("projects.view_project", id=project.id))


@projects_bp.route("/<int:id>/workflow-documents")
def workflow_documents(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    return render_template(
        "projects/workflow_documents.html",
        project=project,
        document_groups=workflow_document_groups(project),
        breadcrumb_items=[
            {"label": "Projects", "url": url_for("projects.list_projects")},
            {"label": project.name, "url": url_for("projects.view_project", id=project.id)},
            {"label": "Workflow documents", "url": None},
        ],
    )


def _lifecycle_gate():
    gate = require_instance_owner_or_system_administrator()
    if gate is not None:
        return gate
    return None


def _scoped_project(project_id):
    org_id = get_current_organization_id()
    return Project.query.filter_by(id=project_id, organization_id=org_id).first_or_404()


def _open_supplier_orders(project) -> list:
    """Supplier orders not yet resolved (placed, confirmed or with a problem reported), whatever their delivery date and
    including an overdue one: shown before closing so a delivery or a query is not forgotten (job lifecycle walk, 20 Oct 2026;
    widened 28 Dec 2026). A notice only; closing is unchanged and nothing is cancelled or sent."""
    from app.models.supplier_portal import PO_CONFIRMED, PO_PLACED, PO_PROBLEM
    from app.services.supplier_hub import project_purchase_orders

    rows = []
    for row in project_purchase_orders(organization_id=project.organization_id, project_id=project.id):
        if row["order"].status in (PO_PLACED, PO_CONFIRMED, PO_PROBLEM):
            rows.append(row)
    return rows


@projects_bp.route("/<int:id>/close", methods=["GET", "POST"], endpoint="close_project")
def close_project_action(id):
    denied = _lifecycle_gate()
    if denied is not None:
        return denied
    project = _scoped_project(id)
    open_punch_items = list_open_punch_list_items(
        project, organization_id=project.organization_id
    )
    open_punch_count = len(open_punch_items)
    from app.services.accounting import billed_over_contract

    over_billed = billed_over_contract(project.organization_id, project.id)
    if request.method == "GET":
        if project.operating_state != OPERATING_STATE_ACTIVE:
            flash(contractor_copy.PROJECT_ALREADY_CLOSED, "error")
            return redirect(url_for("projects.view_project", id=project.id))
        return render_template(
            "projects/close_confirm.html",
            project=project,
            open_punch_count=open_punch_count,
            open_orders=_open_supplier_orders(project),
            over_billed=over_billed,
            close_basis=close_basis(project),
            seen_cycle=lifecycle_cycle(project.id),
        )
    confirming = bool(request.form.get("confirm_open_punch") or request.form.get("confirm_over_billed"))
    try:
        close_project(
            project,
            current_user,
            confirm_open_punch=request.form.get("confirm_open_punch"),
            confirm_over_billed=request.form.get("confirm_over_billed"),
            # an acknowledgement is of what the page showed: it is refused if the punch items or the billing have changed since
            seen_basis=request.form.get("close_basis", "") if confirming else None,
            seen_cycle=request.form.get("seen_cycle", ""),
        )
    except ProjectLifecycleUnauthorizedError:
        abort(403)
    except ProjectLifecycleError as exc:
        flash(str(exc), "error")
        from app.services.project_operating_lifecycle import OVER_BILLED_PREFIX

        from app.services.project_operating_lifecycle import STALE_CLOSE, STALE_LIFECYCLE

        if str(exc) == STALE_LIFECYCLE:
            return redirect(url_for("projects.close_project", id=project.id) if project.operating_state == OPERATING_STATE_ACTIVE
                            else url_for("projects.view_project", id=project.id))
        if str(exc) in (contractor_copy.PROJECT_CLOSE_OPEN_PUNCH_REQUIRED, STALE_CLOSE) or str(exc).startswith(OVER_BILLED_PREFIX):
            db.session.expire_all()
            return render_template(
                "projects/close_confirm.html",
                project=project,
                open_punch_count=len(list_open_punch_list_items(project, organization_id=project.organization_id)),
                open_orders=_open_supplier_orders(project),
                over_billed=billed_over_contract(project.organization_id, project.id),
                close_basis=close_basis(project),
            ), 400
        return redirect(url_for("projects.view_project", id=project.id))
    flash(contractor_copy.PROJECT_CLOSED_FLASH, "success")
    return redirect(url_for("projects.view_project", id=project.id))


@projects_bp.route("/<int:id>/reopen", methods=["GET", "POST"], endpoint="reopen_project")
def reopen_project_action(id):
    denied = _lifecycle_gate()
    if denied is not None:
        return denied
    project = _scoped_project(id)
    if request.method == "GET":
        if project.operating_state != OPERATING_STATE_CLOSED:
            flash(contractor_copy.PROJECT_ALREADY_CURRENT, "error")
            return redirect(url_for("projects.view_project", id=project.id))
        return render_template(
            "projects/reopen_confirm.html",
            project=project,
            seen_cycle=lifecycle_cycle(project.id),
        )
    try:
        reopen_project(project, current_user, seen_cycle=request.form.get("seen_cycle", ""))
    except ProjectLifecycleUnauthorizedError:
        abort(403)
    except ProjectLifecycleError as exc:
        flash(str(exc), "error")
        return redirect(url_for("projects.view_project", id=project.id))
    flash(contractor_copy.PROJECT_REOPENED_FLASH, "success")
    return redirect(url_for("projects.view_project", id=project.id))


@projects_bp.route("/new", methods=["GET", "POST"])
def create_project():
    org_id = get_current_organization_id()
    from app.services.time_entry import customer_clients_only  # the own-company record is not a customer

    clients = customer_clients_only(Client.query.filter_by(organization_id=org_id), org_id).order_by(Client.name.asc()).all()
    options = _context_options()
    options.update(_guided_form_options(org_id))
    from app.services.project_lead import ProjectLeadError, lead_choices, set_project_lead

    options["project_lead_people"] = lead_choices(org_id)
    options.update(_set_up_defaults(org_id, clients))

    def _form_again(settings_problem=False):
        # Set Up This Project (Slice C): show the screen again with what was typed, after a refusal. A refusal about
        # the project settings opens them (viewport-first, 2 Nov 2026: they are closed otherwise).
        return render_template("projects/form.html", clients=clients, values=request.form,
                               settings_problem=settings_problem, **options)

    if request.method == "POST":
        wizard_run = _wizard_run_for_create(org_id)
        if wizard_run is not None and wizard_run.project_id:
            flash("This project is already created. Nothing new was made.", "success")
            return redirect(url_for("wizards.step", run_id=wizard_run.id, step_key="location"))
        location_form = request.form
        if wizard_run is not None:
            location_form = _wizard_location_form(wizard_run, org_id)
        name = request.form.get("name", "").strip()
        client_id = request.form.get("client_id", type=int)
        new_customer = wizard_run is None and request.form.get("customer_mode") == "new"
        if new_customer:
            client_id = None  # created below, in the same transaction as the project

        if wizard_run is not None and not (request.form.get("contractor_role") or "").strip():
            # Start a New Project, Details (compact five steps, 28 Oct 2026): your role is chosen with the details.
            flash("Choose your role on this job, then press Continue. Everything you typed is kept.", "error")
            return _wizard_create_failed(wizard_run)
        new_customer_name = " ".join((request.form.get("new_customer_name") or "").split())
        if not name or not (client_id or (new_customer and new_customer_name)):
            flash("Project name and client are required.", "error")
            return _wizard_create_failed(wizard_run) or _form_again()

        if not new_customer:
            # Verify client belongs to current organization
            client = Client.query.filter_by(id=client_id, organization_id=org_id).first()
            if not client:
                flash("Invalid client selection.", "error")
                return _wizard_create_failed(wizard_run) or _form_again()

        context_data = {
            "project_type": request.form.get("project_type", "").strip(),
            "pricing_posture": request.form.get("pricing_posture", "").strip(),
            "execution_risk": request.form.get("execution_risk", "").strip(),
            "schedule_condition": request.form.get("schedule_condition", "").strip(),
            "site_condition": request.form.get("site_condition", "").strip(),
            "estimate_stage": request.form.get("estimate_stage", "").strip(),
            "delivery_model": request.form.get("delivery_model", "").strip(),
            "justification_reason": request.form.get("justification_reason", "").strip(),
            "change_summary": "Initial project commercial decision gate",
        }
        if (request.form.get("guided_project_type") or "").strip() == "OTHER" and not (request.form.get("description") or "").strip():
            # Custom project (Joel, 15 Nov 2026): a unique job has no standard type, so it is described in words.
            flash("Describe this custom project: say what is being built.", "error")
            return _wizard_create_failed(wizard_run) or _form_again()
        if wizard_run is None:
            # Set Up This Project (Slice C): a setting left out is filled in from the company defaults, and the
            # commercial project type from what is being built. A value that was sent is validated as before.
            _fill_set_up_defaults(context_data, request.form.get("guided_project_type", ""), options)

        try:
            if new_customer:
                from app.services import clients as customer_rules

                client = customer_rules.create_client(org_id, {
                    "name": new_customer_name, "email": request.form.get("new_customer_email", ""),
                    "phone": request.form.get("new_customer_phone", "")}, commit=False)
                client_id = client.id
            project = Project(
                organization_id=org_id,
                name=name,
                address=request.form.get("address", "").strip(),
                status=request.form.get("status", "Lead"),
                description=request.form.get("description", "").strip(),
                client_id=client_id,
            )
            db.session.add(project)
            db.session.flush()
            if wizard_run is None and request.form.get("site_id"):
                from app.services.company_admin import CompanyAdminError, select_project_site

                try:
                    select_project_site(org_id, project, request.form.get("site_id"))
                except CompanyAdminError as exc:
                    db.session.rollback()
                    flash(str(exc), "error")
                    return _form_again()
            from app.services.project_identity import set_client_project_number

            identity = set_client_project_number(project, request.form.get("client_project_number", ""),
                                                 actor=form_actor("created_by") or current_actor_display_name(),
                                                 user_id=getattr(current_user, "id", None),
                                                 reason="Entered when the project was created")
            if request.form.get("project_lead_user_id"):
                set_project_lead(organization_id=org_id, project_id=project.id,
                                 user_id=request.form.get("project_lead_user_id"), commit=False)

            created_by = form_actor("created_by")
            create_initial_commercial_context(
                project_id=project.id,
                data=context_data,
                created_by=created_by,
                organization_id=org_id,
                commit=False,
            )
            establish_project_location_and_profile(
                project.id,
                location_payload_from_form(location_form),
                request.form.get("permit_context_class"),
                organization_id=org_id,
                generated_by=created_by,
                commit=False,
            )
            if wizard_run is not None:
                from app.wizards.service import claim_project, record

                if not claim_project(wizard_run.id, org_id, project.id):
                    # Pressed twice, or sent from two windows: the first press made the project.
                    db.session.rollback()
                    flash("This project is already created. Nothing new was made.", "success")
                    return redirect(url_for("wizards.step", run_id=wizard_run.id, step_key="location"))
                record(wizard_run, "PROJECT_CREATED", actor=created_by or current_actor_display_name(),
                       step="location", detail=f"Project {project.id}: {project.name}"[:600],
                       user_id=getattr(current_user, "id", None))

            saved_id = project.id
            db.session.commit()
        except (CommercialContextValidationError, PermitFoundationError, ProjectLeadError, ProjectIdentityError) as e:
            db.session.rollback()
            flash(e.user_message if isinstance(e, CommercialContextValidationError) else str(e), "error")
            return _wizard_create_failed(wizard_run) or _form_again(
                settings_problem=isinstance(e, (CommercialContextValidationError, ProjectLeadError)))
        except Exception as e:
            from app.services.clients import ClientError

            db.session.rollback()
            if isinstance(e, ClientError):
                flash(str(e), "error")
            else:
                current_app.logger.exception("Project creation failed before setup finished")
                flash("We couldn’t confirm the save. Check Projects for this job before trying again.", "error")
            return _wizard_create_failed(wizard_run) or _form_again()

        # The project now exists. A later failure must never offer the creation form again.
        try:
            from app.services.accounting_project_sync import project_changed

            project_changed(project, actor=current_user)  # QuickBooks customer, project and job code (when switched on)
            flash(f"Project {project.project_number} created.", "success")
            if identity["duplicates"]:
                flash("Note: this client already has a project with Client Project # "
                      f"{project.client_project_number} ({', '.join(p.project_number or p.name for p in identity['duplicates'])}). "
                      "Check it is not the same job.", "warning")
            if wizard_run is not None:
                from app.wizards.new_project import start_estimate_after_create

                problem = start_estimate_after_create(wizard_run, project,
                                                      actor=created_by or current_actor_display_name(),
                                                      user_id=getattr(current_user, "id", None))
                if problem:
                    flash(problem, "error")
                    return redirect(url_for("wizards.step", run_id=wizard_run.id, step_key="location"))
                return redirect(url_for("wizards.step", run_id=wizard_run.id, step_key="documents"))
            guided_next = _guided_after_create(project, org_id, options)
            follow_on = _plan_start_after_create(project, org_id)
            if guided_next and (request.form.get("plan_start") or "later") != "generate":
                return guided_next  # the plan (if any) is uploaded; the estimate comes next
            if follow_on:
                return follow_on
            return redirect(url_for("projects.project_setup", id=project.id))

        except Exception:
            db.session.rollback()
            current_app.logger.exception("Follow-up setup failed for saved project %s", saved_id)
            flash("Your project was saved. Check the remaining setup steps here. You don’t need to create it again.", "warning")
            return redirect(url_for("projects.project_setup", id=saved_id))

    from app.services.company_admin import project_values_for_site

    start_values = project_values_for_site(org_id, request.args.get("client_id"), request.args.get("site_id"))
    return render_template("projects/form.html", clients=clients, values=start_values, **options)


# Set Up This Project (Task-First UX, Slice C, 1 Nov 2026): the company defaults the screen pre-fills (the same
# values the form and the Start a New Project wizard always started with; app/wizards/new_project.FORM_DEFAULTS).
SET_UP_SETTING_DEFAULTS = {"pricing_posture": "Competitive", "execution_risk": "Normal", "schedule_condition": "Normal",
                           "site_condition": "Normal", "estimate_stage": "Preliminary", "delivery_model": "Self-Perform"}


def _set_up_defaults(org_id, clients):
    from app.services.clients import location_values

    lead_ids = {str(p["id"]) if isinstance(p, dict) else str(getattr(p, "id", "")) for p in _lead_choices_safe(org_id)}
    me = str(getattr(current_user, "id", "") or "")
    return {"setting_defaults": SET_UP_SETTING_DEFAULTS,
            "default_project_lead_id": me if me in lead_ids else "",
            "client_addresses": {c.id: location_values(c) for c in clients}}


def _lead_choices_safe(org_id):
    from app.services.project_lead import lead_choices

    try:
        return lead_choices(org_id)
    except Exception:  # noqa: BLE001 - the default lead is a convenience only
        return []


def _fill_set_up_defaults(context_data, guided_project_type, options):
    from app.services.guided_estimating import COMMERCIAL_TYPE_HINT

    if not context_data["project_type"]:
        context_data["project_type"] = COMMERCIAL_TYPE_HINT.get((guided_project_type or "").strip(), "New Build")
    for field, value in SET_UP_SETTING_DEFAULTS.items():
        if not context_data[field]:
            context_data[field] = value


def _wizard_run_for_create(org_id):
    """Start a New Project wizard (24 Oct 2026): the run this form was sent from, in this company, or None."""
    run_id = request.form.get("wizard_run", type=int)
    if not run_id:
        return None
    from app.wizards.service import WizardError, contractor_run

    try:
        run = contractor_run(org_id, run_id)
    except WizardError:
        abort(404)
    if run.wizard_key != "NEW_PROJECT" or not run.is_active:
        abort(404)
    return run


def _wizard_location_form(wizard_run, org_id):
    """Start a New Project, Details (step 3; 27 Oct 2026): keep what was typed in the run first (a refusal never
    loses it), and fill an empty job address from the chosen customer when "Same as customer address" is ticked."""
    from app.wizards.new_project import LOCATION_FIELDS
    from app.wizards.service import WizardError, save_draft

    try:
        save_draft(wizard_run, {k: request.form.get(k, "") for k in LOCATION_FIELDS}, allowed=LOCATION_FIELDS,
                   step="location", actor=current_actor_display_name() or "Signed-in user",
                   user_id=getattr(current_user, "id", None))
    except WizardError:
        pass
    values = {k: request.form.get(k, "") for k in ("street", "municipality", "province_state", "postal_zip",
                                                   "country")}
    if request.form.get("same_as_customer") and not (values["street"] or "").strip():
        from app.services.clients import location_values

        client = Client.query.filter_by(id=request.form.get("client_id", type=int), organization_id=org_id).first()
        copied = location_values(client)
        if copied.get("street"):
            values.update({k: copied.get(k, "") for k in values})
    return values


def _wizard_create_failed(wizard_run):
    """Sent from the wizard: back to its location step, where every answer is still kept in the draft."""
    if wizard_run is None:
        return None
    return redirect(url_for("wizards.step", run_id=wizard_run.id, step_key="location"))


def _guided_form_options(org_id):
    """Guided Estimating on New Project (23 Oct 2026): project type, contractor role, and a carried calculation."""
    from app.models.guided_estimating import CONTRACTOR_ROLE_LABELS, PROJECT_TYPE_LABELS
    from app.models.project_calculation import CALCULATORS
    from app.services.calculator_projects import get_carry, restore_url
    from app.services.guided_estimating import COMMERCIAL_TYPE_HINT

    token = request.values.get("carry")
    carry = get_carry(organization_id=org_id, user_id=getattr(current_user, "id", None), token=token) if token else None
    return {
        "guided_project_types": PROJECT_TYPE_LABELS,
        "guided_roles": CONTRACTOR_ROLE_LABELS,
        "guided_commercial_hint": COMMERCIAL_TYPE_HINT,
        "start_guided": bool(request.values.get("guided") or carry),
        "carry": carry,
        "carry_label": CALCULATORS.get(carry.calculator, carry.calculator) if carry else "",
        "carry_cancel_url": restore_url(carry) if carry else "",
    }


def _guided_after_create(project, org_id, options):
    """After the project is saved: keep the carried calculation on it, and start the guided estimate if asked."""
    from app.services import calculator_projects as CP
    from app.services import guided_estimating as G

    carry, record, guided = options.get("carry"), None, None
    try:
        if carry is not None:
            record = CP.attach_carry(carry, project, user_id=getattr(current_user, "id", None),
                                     actor_display_name=current_actor_display_name(fallback="Office"))
        # Set Up This Project (Slice C): "Start the estimate" is on by default, so it starts only when what is being
        # built and your role were both chosen; otherwise the project page's next step asks for them later.
        if (request.form.get("start_guided") and request.form.get("guided_project_type", "").strip()
                and request.form.get("contractor_role", "").strip()):
            guided = G.start_guided_estimate(organization_id=org_id, project_id=project.id,
                                             project_type=request.form.get("guided_project_type", ""),
                                             contractor_role=request.form.get("contractor_role", ""),
                                             actor=current_actor_display_name(fallback="Office"),
                                             user_id=getattr(current_user, "id", None))
    except (CP.CalculatorProjectError, G.GuidedEstimatingError) as exc:
        db.session.rollback()
        flash(f"The project was saved. {exc} You can start the estimate from the project page.", "error")
    if guided is not None:
        from app.services import selected_work as W
        if W.is_selected_work(guided):
            if record is not None:
                flash(f"Your {record.calculator_label} result is saved on the project. What work are we doing? "
                      "Add the work it belongs to; the result then waits for that work's review.", "success")
            else:
                flash("Project saved. What work are we doing?", "success")
        elif record is not None:
            flash(f"Your {record.calculator_label} result is saved on the project. Choose who does each stage and "
                  "finalize the scope; the result then waits for its stage's review.", "success")
        else:
            flash("Choose who does each stage.", "success")
        return redirect(url_for("guided.scope", project_id=project.id))
    if record is not None:
        flash(f"Your {record.calculator_label} result is saved on the project.", "success")
        return redirect(url_for("guided.calculation", project_id=project.id, calculation_id=record.id))
    return None


@projects_bp.route("/plan-details", methods=["POST"])
def plan_details():
    """What a dropped plan PDF says about the job (Joel, 15 Nov 2026): suggestions only, nothing is saved here."""
    from app.plan_intelligence.services import PDF_MAGIC, get_max_upload_bytes
    from app.plan_intelligence.title_block import read_plan_details

    file_storage = request.files.get("plan_file")
    data = file_storage.read(get_max_upload_bytes() + 1) if file_storage is not None else b""
    if not data or not data.startswith(PDF_MAGIC) or len(data) > get_max_upload_bytes():
        return jsonify({"ok": False, "message": "Choose a PDF plan."}), 400
    details = read_plan_details(data)
    return jsonify({"ok": True, "details": details, "found": any(details.values())})


def _plan_start_after_create(project, org_id):
    """New project, step two (23 Oct 2026): upload the plan PDF now, or go straight to the drawing tools.

    Either choice records that drawings are required. A failed upload never undoes the project."""
    choice = (request.form.get("plan_start") or "later").strip()
    if choice == "none":
        # Set Up This Project (Slice C): "No drawings needed" is answered on the same screen (the retired wizard's
        # Plans step), recorded by the same service as the project page's choice.
        try:
            set_project_drawing_requirement(organization_id=org_id, project_id=project.id, requirement="NOT_REQUIRED")
        except ProjectDrawingRequirementError:
            pass
        return None
    if choice not in ("upload", "generate"):
        return None
    try:
        set_project_drawing_requirement(organization_id=org_id, project_id=project.id, requirement="REQUIRED")
    except ProjectDrawingRequirementError:
        pass
    if choice == "generate":
        return redirect(url_for("construction_drawings.index", project_id=project.id))
    file_storage = request.files.get("plan_file")
    if file_storage is None or not (file_storage.filename or "").strip():
        flash("Choose the plan PDF to upload.", "error")
        return redirect(url_for("plan_intelligence.upload_plan", project_id=project.id))
    from app.plan_intelligence.services import PlanIntelligenceServiceError, upload_plan_pdf

    try:
        document = upload_plan_pdf(project, file_storage, notes="Added when the project was created.")
    except PlanIntelligenceServiceError as exc:
        flash(f"The project was saved, but the plan was not uploaded: {exc}", "error")
        return redirect(url_for("plan_intelligence.upload_plan", project_id=project.id))
    except Exception:  # the project is already saved and committed: a plan problem never reads as a failed project
        current_app.logger.exception("Plan upload failed after project %s was created", project.id)
        db.session.rollback()
        flash("The project was saved, but the plan was not uploaded. Try the upload again from the project's plan page.",
              "error")
        return redirect(url_for("plan_intelligence.upload_plan", project_id=project.id))
    from app.plan_intelligence.services import record_plan_details

    try:
        record_plan_details(document, designer=request.form.get("plan_designer"), version=request.form.get("plan_version"))
    except Exception:  # the plan is saved; the two optional details can be added again from the plan page
        current_app.logger.exception("Plan details were not recorded for project %s", project.id)
        db.session.rollback()
    flash("Plan PDF uploaded.", "success")
    return redirect(url_for("plan_intelligence.plan_uploaded", project_id=project.id, document_id=document.id))


@projects_bp.route("/<int:id>/commercial-context/edit", methods=["GET", "POST"])
def edit_commercial_context(id):
    from app.services import stale_edit as SE
    from app.services.company_claim import claim_company

    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    options = _context_options()
    fields = ("project_type", "pricing_posture", "execution_risk", "schedule_condition", "site_condition", "estimate_stage",
              "delivery_model", "justification_reason")

    shown_defaults = {"project_type": "New Build", "pricing_posture": "Competitive", "execution_risk": "Normal",
                      "schedule_condition": "Normal", "site_condition": "Normal", "estimate_stage": "Preliminary",
                      "delivery_model": "Self-Perform", "justification_reason": ""}

    def stored(ctx):
        """What the form shows: the saved version, or the pre-selected defaults when there is none (or only a legacy placeholder)."""
        if ctx is None or ctx.is_legacy_unknown:
            return dict(shown_defaults)
        return {f: (getattr(ctx, f, None) or "") for f in fields}

    def page(ctx, status=200, *, draft=None, unsaved_edits=None):
        snap = stored(ctx)
        return render_template("projects/edit_context.html", project=project, current_context=ctx,
                               values=draft or snap, form_basis=SE.basis_of(snap), unsaved_edits=unsaved_edits, **options), status

    if request.method == "POST":
        claim_company(org_id)  # two tabs saving at once take turns, so versions are numbered one after another
        project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()  # read again, after taking our turn
        current_context = project.current_commercial_context
        context_data = {f: request.form.get(f, "").strip() for f in fields}
        context_data["change_summary"] = request.form.get("change_summary", "").strip() or "Updated commercial decision context"
        now = stored(current_context)
        basis = SE.read_basis(request.form.get("form_basis"))
        if basis is not None:
            merged, clashes = SE.merge(basis, {f: context_data[f] for f in fields}, now)
            if clashes:
                db.session.rollback()
                labels = {"pricing_posture": "Pricing approach", "execution_risk": "Job risk",
                          "justification_reason": "Reason for these settings", "delivery_model": "Who does the work",
                          "schedule_condition": "Schedule", "site_condition": "Site conditions"}
                edits = [(labels.get(key, key.replace("_", " ").capitalize()), context_data[key]) for key in fields
                         if context_data[key] not in (basis.get(key), now[key])]
                if request.form.get("change_summary", "").strip():
                    edits.append(("Change summary", context_data["change_summary"]))
                return page(current_context, 409, unsaved_edits=edits)
            context_data.update(merged)
            if (current_context is not None and not current_context.is_legacy_unknown and merged == now):
                db.session.rollback()
                flash("These project settings are already saved. No new version was made.", "success")
                return redirect(url_for("projects.view_project", id=project.id))
        try:
            update_commercial_context(
                project_id=project.id,
                data=context_data,
                updated_by=request.form.get("updated_by", "Estimator").strip() or "Estimator",
                change_summary=context_data["change_summary"],
                organization_id=org_id,
                commit=True,
            )
            flash("Project settings saved as a new version.", "success")
            return redirect(url_for("projects.view_project", id=project.id))
        except CommercialContextValidationError as e:
            db.session.rollback()
            flash(e.user_message, "error")
            return page(project.current_commercial_context, draft=context_data)

    return page(project.current_commercial_context)


@projects_bp.route("/<int:id>/lead", methods=["GET", "POST"])
def edit_project_lead(id):
    """Project Lead (Joel, 24 Oct 2026): optional, one of the company's authorized people. Grants no permission."""
    from app.services.project_lead import ProjectLeadError, lead_choices, set_project_lead
    from app.services.return_path import from_request

    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    people = lead_choices(org_id)
    back = from_request()
    if request.method == "POST":
        try:
            changed = set_project_lead(organization_id=org_id, project_id=project.id,
                                       user_id=request.form.get("project_lead_user_id"))
        except ProjectLeadError as exc:
            flash(str(exc), "error")
            return render_template("projects/project_lead.html", project=project, people=people,
                                   return_to=back), 400
        from app.services.project_lead import lead_name

        flash(f"Project Lead: {lead_name(project)}." if changed else "The Project Lead is unchanged.", "success")
        return redirect(back or url_for("projects.view_project", id=project.id))
    return render_template("projects/project_lead.html", project=project, people=people, return_to=back)


@projects_bp.route("/<int:id>/site", methods=["GET", "POST"])
def edit_project_site(id):
    """V2-017: link the job to one of its customer's saved sites (or clear it). The printed address is not changed."""
    from app.services.company_admin import CompanyAdminError, locations_for, project_site, select_project_site, site_use

    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    if request.method == "POST":
        try:
            choice = request.form.get("site_id")
            if choice is None:
                raise CompanyAdminError("Choose a site or select No saved site to remove the link.")
            if choice == "keep":
                flash("The job site is unchanged.", "success")
                return redirect(url_for("projects.view_project", id=project.id))
            loc = select_project_site(org_id, project, choice)
            db.session.commit()
        except CompanyAdminError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return redirect(url_for("projects.edit_project_site", id=project.id))
        flash(f"This job is at {loc.label}." if loc else "No saved site is linked to this job.", "success")
        nxt = request.form.get("next") or ""
        if nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt:  # same-site paths only
            return redirect(nxt)
        return redirect(url_for("projects.view_project", id=project.id))
    sites = [s for s in locations_for(org_id, project.client_id) if site_use(s) != "billing"]
    current = project_site(org_id, project)
    return render_template("projects/project_site.html", project=project, next_url=request.args.get("next", ""),
                           sites=sites, current=current, keep_current=current is not None and current not in sites)


@projects_bp.route("/<int:id>/client", methods=["GET", "POST"])
def correct_project_client_page(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    clients = (
        Client.query.filter_by(organization_id=org_id)
        .order_by(Client.name.asc())
        .all()
    )
    client_in_company = any(row.id == project.client_id for row in clients)
    if request.method == "POST":
        try:
            correct_project_client(
                organization_id=org_id,
                project_id=project.id,
                client_id=request.form.get("client_id", type=int),
            )
        except ProjectClientError as exc:
            flash(str(exc), "error")
            return render_template(
                "projects/correct_client.html",
                project=project,
                clients=clients,
                client_in_company=client_in_company,
            ), 400
        from app.services.accounting_project_sync import project_changed

        project_changed(project, actor=current_user)  # QuickBooks: a new customer is noted, never moved silently
        flash("This project now uses the selected client.", "success")
        return redirect(url_for("projects.view_project", id=project.id))
    return render_template(
        "projects/correct_client.html",
        project=project,
        clients=clients,
        client_in_company=client_in_company,
    )


@projects_bp.route("/<int:id>/location/edit", methods=["GET", "POST"])
def edit_project_location(id):
    from app.services import stale_edit as SE
    from app.services.company_claim import claim_company

    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    options = _context_options()

    def stored():
        loc, prof = project.location, project.current_permit_profile
        vals = {f: ((getattr(loc, f, None) or "") if loc else "") for f in ("street", "municipality", "province_state", "postal_zip", "country")}
        vals["permit_context_class"] = prof.permit_context_class if prof else ""
        return vals

    def page(vals, basis, status=200, *, unsaved_edits=None):
        return render_template("projects/edit_location.html", project=project, location=project.location,
                               profile=project.current_permit_profile, vals=vals, form_basis=basis, unsaved_edits=unsaved_edits, **options), status

    if request.method == "POST":
        claim_company(org_id)  # two tabs saving at once take turns
        db.session.refresh(project)
        now = stored()
        typed = {k: (request.form.get(k) or "").strip() for k in now}
        basis_raw = request.form.get("form_basis")
        basis = SE.read_basis(basis_raw)
        merged = typed
        if basis is not None:
            merged, clashes = SE.merge(basis, typed, now)
            if clashes:
                db.session.rollback()
                labels = {"street": "street", "municipality": "municipality", "province_state": "province or state",
                          "postal_zip": "postal or ZIP code", "country": "country", "permit_context_class": "permit context class"}
                edits = [(labels[key].capitalize(), typed[key]) for key in labels
                         if typed[key] not in (basis.get(key), now[key])]
                return page(now, SE.basis_of(now), 409, unsaved_edits=edits)
        try:
            establish_project_location_and_profile(
                project.id,
                {k: merged[k] for k in ("street", "municipality", "province_state", "postal_zip", "country")},
                merged.get("permit_context_class") or request.form.get("permit_context_class"),
                organization_id=org_id,
                generated_by=request.form.get("updated_by", "Estimator").strip() or "Estimator",
                commit=True,
            )
            flash("Structured location and preliminary permit profile updated.", "success")
            return redirect(url_for("projects.view_project", id=project.id))
        except PermitFoundationError as e:
            db.session.rollback()
            flash(str(e), "error")
            return page(typed, basis_raw)  # what the person typed stays on the page, and the form keeps the basis it was opened with

    now = stored()
    return page(now, SE.basis_of(now))


@projects_bp.route("/<int:id>/permit-report", methods=["GET"])
def view_permit_report(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    analysis = current_analysis(project)
    return render_template(
        "projects/permit_report.html",
        project=project,
        analysis=analysis,
        pi=assemble_permit_intelligence_state(project),
        advisory=ADVISORY_AUTHORITY_LANGUAGE,
    )


@projects_bp.route("/<int:id>/permit-report/run", methods=["POST"])
def run_permit_analysis(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    try:
        execute_permit_analysis(
            project.id,
            organization_id=org_id,
            generated_by=current_actor_display_name(),
            commit=True,
        )
        flash("Permit report saved. Earlier reports are unchanged.", "success")
    except PermitIntelligenceError as exc:
        flash(str(exc), "error")
    return redirect(url_for("projects.view_permit_report", id=project.id))


@projects_bp.route("/<int:id>/permit-facts", methods=["POST"])
def add_permit_fact(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    from app.presentation.contractor_copy import PERMIT_FACT_NAMES

    fact = (request.form.get("fact_type") or "").strip()
    names = {label.casefold(): key for key, label in PERMIT_FACT_NAMES.items()}
    raw_numeric = (request.form.get("value_numeric") or "").strip()
    value_numeric = None
    if raw_numeric:
        try:
            value_numeric = float(raw_numeric)
            if not math.isfinite(value_numeric):
                raise ValueError
        except ValueError:
            flash("Enter a number such as 88.5. Put the unit in the next field.", "error")
            return view_permit_report(id), 400
    try:
        record_project_permit_fact(
            project.id,
            organization_id=org_id,
            fact_type=names.get(fact.casefold(), fact),
            value_text=(request.form.get("value_text") or "").strip() or None,
            value_numeric=value_numeric,
            unit=(request.form.get("unit") or "").strip() or None,
            source_type=(request.form.get("source_type") or "MANUAL_REVIEWED").strip(),
            source_label=(request.form.get("source_label") or "").strip() or None,
            page_sheet_citation=(request.form.get("page_sheet_citation") or "").strip()
            or None,
            review_status=(request.form.get("review_status") or "REVIEWED").strip(),
            reviewed_by=current_actor_display_name(),
            commit=True,
        )
        flash("Project fact saved.", "success")
    except PermitIntelligenceError as exc:
        flash(str(exc), "error")
        return view_permit_report(id), 400
    return redirect(url_for("projects.view_permit_report", id=project.id))


@projects_bp.route("/<int:id>/permit-report.pdf", methods=["GET"])
def download_permit_report_pdf(id):
    org_id = get_current_organization_id()
    project = Project.query.filter_by(id=id, organization_id=org_id).first_or_404()
    analysis = current_analysis(project)
    if analysis is None:
        flash("No Permit Report snapshot exists yet.", "error")
        return redirect(url_for("projects.view_permit_report", id=project.id))
    pdf = generate_permit_report_pdf(analysis)
    return send_file(
        pdf,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"permit-approvals-report-v{analysis.version_number}.pdf",
    )


import app.routes.project_contract  # noqa: E402,F401 — registers contract review routes
