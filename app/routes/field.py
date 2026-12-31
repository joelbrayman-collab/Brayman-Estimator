"""FG-021 Field Web V1 — Today + Project confirmation + Capture.

Purpose-built iPhone Safari surface. BUILD remains the system of record.
No office sidebar. Same FG-018 session. No PWA.
"""

from datetime import date
from app.services.local_time import local_today
from io import BytesIO

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_login import current_user

from app.services.build import (
    list_field_events,
    list_originals,
)
from app.services.organizations import get_current_organization
from app.presentation.field_format import (
    field_adjacent_month,
    field_calendar_weekday_headings,
    field_month_calendar,
    field_month_title,
    field_my_work_heading,
    field_today_heading,
    field_today_natural_date,
    field_today_weekday,
)
from app.services.schedule import (
    FIELD_SCOPE_COMPANY,
    FIELD_SCOPE_WORKER,
    assemble_field_schedule,
    calendar_month_bounds,
    calendar_week_bounds,
    field_month_bounds,
    suggest_time_attribution,
)
from app.models.project import OPERATING_STATE_ACTIVE
from app.presentation.contractor_copy import PROJECT_CLOSED_FLASH
from app.services.shared_api import get_organization_project, list_current_operating_projects
from app.services.time_entry import (
    TimeEntryError,
    TimeEntryForbiddenError,
    TimeEntryNotFoundError,
    get_company_time_project,
    get_time_entry,
    is_company_time_project,
    list_time_work_choices,
    recent_worker_activities,
    recent_worker_time,
    resubmit_time,
    time_revision,
    returned_time_for_worker,
    submit_time,
    time_entry_presentation,
    worker_time_totals,
)
from app import db
from app.services.work_scope import WorkScopeError, actor_name, create_extra_work  # noqa: F401
from app.services.work_structure import list_project_work_elements

field_bp = Blueprint("field", __name__, url_prefix="/field")


@field_bp.context_processor
def _field_rendered_at():
    """When the server made this page (UTC). Lets the phone tell a fresh page from a kept offline copy
    and an old page brought back to the foreground (Joel, 19 Oct 2026, schedule freshness)."""
    from datetime import datetime, timezone

    return {"field_rendered_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}

CONFIRMED_PROJECT_SESSION_KEY = "field_confirmed_project_id"
LAST_TIME_ELEMENT_SESSION_KEY = "field_last_time_element_id"


def _organization():
    return get_current_organization()


def _confirmed_project_id():
    try:
        return int(session.get(CONFIRMED_PROJECT_SESSION_KEY))
    except (TypeError, ValueError):
        return None


def _clear_confirmed_project() -> None:
    session.pop(CONFIRMED_PROJECT_SESSION_KEY, None)


def _set_confirmed_project(organization_id: str, project_id: int) -> bool:
    """Confirm a Project as the current operating Field Project.

    Fail-closed: same organization, Project exists, operating_state=ACTIVE.
    CLOSED and missing Projects are never written to session.
    """
    project = get_organization_project(organization_id, project_id)
    if project is None:
        return False
    if getattr(project, "operating_state", None) != OPERATING_STATE_ACTIVE:
        return False
    session[CONFIRMED_PROJECT_SESSION_KEY] = int(project.id)
    return True


def _confirmed_operating_project(organization):
    """Session operating context. Clears missing or CLOSED confirmed ids."""
    confirmed_id = _confirmed_project_id()
    if confirmed_id is None:
        return None
    project = get_organization_project(organization.id, confirmed_id)
    if project is None or getattr(project, "operating_state", None) != OPERATING_STATE_ACTIVE:
        _clear_confirmed_project()
        return None
    ids = _visible_ids(organization)
    if ids is not None and project.id not in ids:
        _clear_confirmed_project()
        return None
    return project


def _is_confirmed_operating(organization, project_id: int) -> bool:
    operating = _confirmed_operating_project(organization)
    return operating is not None and operating.id == int(project_id)


def _project_is_active(project) -> bool:
    return getattr(project, "operating_state", None) == OPERATING_STATE_ACTIVE


def _visible_ids(organization):
    """None for office users; for field-only crew, the projects they are assigned to (21 Oct 2026)."""
    from app.services.access_domains import field_visible_project_ids

    return field_visible_project_ids(current_user, organization.id)


def _visible_projects(organization):
    rows = list_current_operating_projects(organization.id)
    ids = _visible_ids(organization)
    return rows if ids is None else [p for p in rows if p.id in ids]


def _remember_wanted(project_id: int, action: str) -> None:
    """The page the worker was opening when the job had to be confirmed first, so the confirmation offers it (kept in the
    session, not in the address, so the redirect stays as it was)."""
    session["field_confirm_wanted"] = {"project": project_id, "action": action}


def _take_wanted(project_id: int):
    wanted = session.pop("field_confirm_wanted", None)
    if isinstance(wanted, dict) and wanted.get("project") == project_id and wanted.get("action") in ("capture", "extra_work"):
        return wanted["action"]
    return None


def _project_or_redirect(organization, project_id: int):
    project = get_organization_project(organization.id, project_id)
    if project is None:
        return None
    ids = _visible_ids(organization)
    if ids is not None and project.id not in ids:
        return None  # crew see only the jobs they are assigned to
    return project


def _restrict_view(view, organization):
    """Company today for field-only crew: only the jobs they are assigned to."""
    ids = _visible_ids(organization)
    if ids is None:
        return view
    from app.presentation.field_format import field_group_schedule_cards

    view["cards"] = [c for c in view.get("cards", []) if c.get("project_id") in ids]
    view["groups"] = field_group_schedule_cards(view["cards"])
    for day in view.get("days", []):
        day["cards"] = [c for c in day["cards"] if c.get("project_id") in ids]
        day["groups"] = field_group_schedule_cards(day["cards"])
        day["deliveries"] = [d for d in day.get("deliveries", []) if d.get("project_id") in ids]
    return view


def _recent_cards(organization_id: str, project_id: int, *, limit: int = 8):
    cards = []
    for event in list_field_events(organization_id, project_id)[:limit]:
        originals = list_originals(event)
        text_excerpt = None
        image_original_id = None
        has_audio = False
        for original in originals:
            if original.kind == "text" and text_excerpt is None:
                body = (original.text_body or "").strip()
                text_excerpt = body[:140] + ("…" if len(body) > 140 else "")
            elif original.kind == "image" and image_original_id is None:
                image_original_id = original.id
            elif original.kind == "audio":
                has_audio = True
        cards.append(
            {
                "event": event,
                "text_excerpt": text_excerpt,
                "image_original_id": image_original_id,
                "has_audio": has_audio,
            }
        )
    return cards


@field_bp.route("")
@field_bp.route("/")
def field_root():
    return redirect(url_for("field.today"), code=302)


@field_bp.route("/today")
def today():
    organization = _organization()
    projects = _visible_projects(organization)
    project = _confirmed_operating_project(organization)
    recent = []
    if project is not None:
        recent = _recent_cards(organization.id, project.id)
    return render_template(
        "field/today.html",
        project=project,
        projects=projects,
        recent=recent,
        schedule=assemble_field_schedule(
            organization.id,
            worker_user_id=current_user.id,
            window_start=local_today(),
            window_end=local_today(),
            scope=FIELD_SCOPE_WORKER,
            today=local_today(),
        ),
        today_heading=field_today_heading(),
        today_weekday=field_today_weekday(),
        today_natural_date=field_today_natural_date(),
        my_work_heading=field_my_work_heading(current_user.display_name),
        returned_time_count=len(
            returned_time_for_worker(worker_user_id=current_user.id, organization_id=organization.id)
        ),
        banked=_banked_card(organization.id),
        company_project=_active_company_project(organization.id),
        actor_name=current_user.display_name,
        quick_actions=_quick_actions(organization, project),
        reminder=_crew_reminder(organization.id),
        service_calls=_my_service_calls(organization.id),
        service_waiting=_my_waiting_calls(organization.id),
        service_entries=_my_call_entries(organization.id),
        service_deficiencies=_my_deficiencies(organization.id),
        service_sent_back=_my_sent_back(organization.id),
        service_cycles=_my_cycles(organization.id),
        **_delivery_context(organization.id),
    )


@field_bp.route("/service/<int:order_id>/<step>", methods=["POST"])
def service_step(order_id, step):
    from app.services import service_work_orders as sw
    to = {"start": "IN_PROGRESS", "done": "AWAITING_APPROVAL"}.get(step)
    if to is None:
        abort(404)
    try:
        sw.technician_advance(_organization().id, order_id, user=current_user, to_status=to,
                              note=request.form.get("note", ""), seen_status=request.form.get("seen_status") or None,
                              seen_cycle=request.form.get("seen_cycle"))
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("Started." if to == "IN_PROGRESS" else "Sent for the customer to confirm.", "success")
    return redirect(url_for("field.today"))


def _delivery_context(organization_id):
    """On the isolated schema only: the purchase orders on each of this technician's calls (lines and quantities, never a price) and
    one fresh id per order for this page load, so a double press is the same confirmation."""
    import secrets
    from app.services import service_receipt_profit as rp

    if not rp.available():
        return {"service_orders": {}, "delivery_tokens": {}}
    orders = {}
    for o in _my_service_calls(organization_id):
        found = rp.field_orders(organization_id, o.id)
        if found:
            orders[o.id] = found
    return {"service_orders": orders,
            "delivery_tokens": {po["id"]: secrets.token_hex(16) for found in orders.values() for po in found}}


@field_bp.route("/service/<int:order_id>/delivery/<int:po_id>", methods=["POST"])
def service_delivery(order_id, po_id):
    """The assigned technician confirms what arrived on a purchase order for their own call. Any other person's call, a company
    without the isolated schema, a repeated or unknown line or a bad number records nothing."""
    from app.services import service_purchasing as sp
    from app.services import service_receipt_profit as rp
    from app.services import service_work_orders as sw

    org, f = _organization().id, request.form
    if not rp.available() or order_id not in {o.id for o in _my_service_calls(org)}:
        abort(404)
    try:
        received = {}
        for key in f.keys():
            if key.startswith("received_"):
                if len(f.getlist(key)) > 1:
                    raise sp.ServicePurchasingError(f"Line {key[9:][:6]} was sent more than once. Nothing was recorded.")
                received[key[9:]] = f.get(key)
        if len(f.getlist("client_uuid")) != 1:
            raise sp.ServicePurchasingError("This confirmation needs its own id. Nothing was recorded.")
        order = sw.get(org, order_id)
        if not any(po["id"] == po_id for po in rp.orders_on_call(org, order.id)):
            raise sp.ServicePurchasingError("That order is not on this call.")
        _, made = sp.confirm_delivery(sp.one_target(organization_id=org, service_work_order_id=order.id), user=current_user, order_id=po_id,
                                      received=received, client_uuid=f.get("client_uuid"), note=f.get("note", ""))
    except (sp.ServicePurchasingError, sw.ServiceError) as exc:
        flash(str(exc), "error")
    else:
        flash("Delivery confirmed." if made else "That delivery was already confirmed. Nothing was added twice.", "success")
    return redirect(url_for("field.today"))


@field_bp.route("/service/<int:order_id>/entry/<kind>", methods=["POST"])
def service_entry(order_id, kind):
    """The technician's time, parts and photos for their own call (no Project involved)."""
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    org, f = _organization().id, request.form
    token = f.get("submission_token")
    try:
        if kind == "time":
            row = sj.add_time(org, order_id, user=current_user, hours=f.get("hours"), note=f.get("note", ""), submission_token=token, seen_cycle=f.get("seen_cycle"))
        elif kind == "part":
            row = sj.add_part(org, order_id, user=current_user, description=f.get("description"), quantity=f.get("quantity"),
                              submission_token=token, seen_cycle=f.get("seen_cycle"))
        elif kind == "photo":
            upload = request.files.get("photo")
            row = sj.add_photo(org, order_id, user=current_user, data=upload.read() if upload else b"",
                               caption=f.get("caption", ""), submission_token=token, seen_cycle=f.get("seen_cycle"))
        else:
            abort(404)
    except sw.ServiceError as exc:
        message = str(exc)
        if message == sw.STALE_CYCLE:
            # nothing is saved, and nothing the technician typed is lost silently: the message repeats it so it can be entered again
            typed = {"time": f"{f.get('hours', '')} h {f.get('note', '')}", "part": f"{f.get('quantity', '')} x {f.get('description', '')}",
                     "photo": "the photo (take it again)"}.get(kind, "")
            message = f"NOT SAVED: {typed.strip()}. {sw.STALE_CYCLE}"
        flash(message, "error")
    else:
        if getattr(row, "replayed", False) and row.status == "REJECTED":
            # an old page pressed again for an entry that was sent back or taken back: say so, never "Saved"
            flash("That entry was sent back or taken back, so it is not on the call. Enter it again with the right figures.", "error")
        elif getattr(row, "replayed", False):
            flash("This form was already used. Nothing new was saved. Check the call before entering any changes.", "info")
        else:
            flash("Saved.", "success")
    return redirect(url_for("field.today"))


@field_bp.route("/service/<int:order_id>/deficiency", methods=["POST"])
def service_deficiency(order_id):
    """The technician notes something left to put right on their own call."""
    from app.services import service_deficiencies as sd
    from app.services import service_work_orders as sw
    try:
        sd.note(_organization().id, order_id, user=current_user, text=request.form.get("text"), as_technician=True,
                seen_cycle=request.form.get("seen_cycle"))
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("Noted. The office can see it.", "success")
    return redirect(url_for("field.today"))


@field_bp.route("/service/<int:order_id>/deficiency/<int:deficiency_id>/fixed", methods=["POST"])
def service_deficiency_fixed(order_id, deficiency_id):
    from app.services import service_deficiencies as sd
    from app.services import service_work_orders as sw
    try:
        sd.resolve(_organization().id, order_id, deficiency_id, user=current_user, outcome="fixed", as_technician=True,
                   note_text=request.form.get("note", ""), seen_cycle=request.form.get("seen_cycle"))
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("Marked fixed.", "success")
    return redirect(url_for("field.today"))


@field_bp.route("/service/<int:order_id>/entry/<int:entry_id>/withdraw", methods=["POST"])
def service_entry_withdraw(order_id, entry_id):
    """Take back my own time or part entry that the office has not looked at yet."""
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    try:
        sj.withdraw_entry(_organization().id, order_id, entry_id, user=current_user, seen_cycle=request.form.get("seen_cycle"))
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("Taken back. Enter it again if it should be there.", "success")
    return redirect(url_for("field.today"))


def _my_waiting_calls(organization_id):
    from app.services import service_work_orders as sw
    return sw.calls_waiting_on_customer(organization_id, current_user.id)


def _my_cycles(organization_id):
    from app.services import service_work_orders as sw
    return {o.id: sw.cycle(organization_id, o.id) for o in sw.calls_for_technician(organization_id, current_user.id, local_today())}


def _my_sent_back(organization_id):
    from app.services import service_work_orders as sw
    return {o.id: sw.last_sent_back(organization_id, o.id) for o in sw.calls_for_technician(organization_id, current_user.id, local_today())}


def _my_deficiencies(organization_id):
    from app.services import service_deficiencies as sd
    from app.services import service_work_orders as sw
    return {o.id: sd.deficiencies(organization_id, o.id) for o in sw.calls_for_technician(organization_id, current_user.id, local_today())}


def _my_call_entries(organization_id):
    """What this technician has entered on each of their calls (newest first), so they can see it saved and what the office did."""
    from app.models.service_job import ServiceJobEntry
    from app.services import service_work_orders as sw
    ids = [o.id for o in sw.calls_for_technician(organization_id, current_user.id, local_today())
           + sw.calls_waiting_on_customer(organization_id, current_user.id)]
    out = {}
    if ids:
        rows = (ServiceJobEntry.query.filter(ServiceJobEntry.organization_id == organization_id,
                                             ServiceJobEntry.work_order_id.in_(ids),
                                             ServiceJobEntry.entered_by_user_id == current_user.id)
                .order_by(ServiceJobEntry.id.desc()).all())
        for r in rows:
            out.setdefault(r.work_order_id, []).append(r)
    return out


def _my_service_calls(organization_id):
    from app.services import service_work_orders as sw
    return sw.calls_for_technician(organization_id, current_user.id, local_today())


def _quick_actions(organization, project):
    from app.routes.field_operations import quick_actions

    return quick_actions(organization, project)


def _crew_reminder(organization_id):
    """Today's end-of-day reminder, showing only what is still outstanding (Magnificent Seven)."""
    from app.models.field_operations import AUDIENCE_CREW
    from app.services.reminders import live_view

    try:
        return live_view(organization_id, current_user, AUDIENCE_CREW, local_today())
    except Exception:  # a reminder must never break the crew's day
        import logging

        logging.getLogger(__name__).exception("field reminder could not be read")
        return None


def _banked_card(organization_id):
    """The person's own banked hours for Field (hours only, under the company's own policy), or None while
    the company has no hours policy and no banked hours."""
    from app.services.banked_hours import worker_summary

    summary = worker_summary(organization_id, current_user.id)
    if summary["policy"] is None and not summary["rows"]:
        return None
    return summary


def _active_company_project(organization_id):
    company = get_company_time_project(organization_id)
    if company is not None and company.operating_state != OPERATING_STATE_ACTIVE:
        return None
    return company


@field_bp.route("/today/print.pdf")
def print_today():
    from app.services.desk_print import render_fact_sheet

    organization = _organization()
    schedule = assemble_field_schedule(
        organization.id,
        worker_user_id=current_user.id,
        window_start=local_today(),
        window_end=local_today(),
        scope=FIELD_SCOPE_WORKER,
        today=local_today(),
    )
    lines = []
    for group in schedule.get("groups") or []:
        for card in group.get("cards") or []:
            work = card.get("element_name") or ""
            if card.get("activity_name"):
                work = f"{work} — {card['activity_name']}"
            lines.append(f"{group.get('project_label') or group.get('project_name')} — {work}")
    payload = render_fact_sheet(
        field_today_heading(),
        [("Today", lines)],
    )
    return send_file(
        BytesIO(payload),
        mimetype="application/pdf",
        as_attachment=False,
        download_name="field-today.pdf",
    )


@field_bp.route("/week")
def week():
    from datetime import timedelta

    from app.services.schedule import field_week_start

    organization = _organization()
    start = field_week_start(request.args.get("start"))
    end = start + timedelta(days=6)
    default_start = field_week_start()
    return render_template(
        "field/week.html",
        week_nav={"prev": (start - timedelta(days=7)).isoformat(), "next": (start + timedelta(days=7)).isoformat(),
                  "is_default": start == default_start,
                  "default_label": "Coming week" if local_today().weekday() == 6 else "This week"},
        view=assemble_field_schedule(
            organization.id,
            worker_user_id=current_user.id,
            window_start=start,
            window_end=end,
            scope=FIELD_SCOPE_WORKER,
        ),
        actor_name=current_user.display_name,
    )


@field_bp.route("/month")
def month():
    organization = _organization()
    today = local_today()
    try:
        year = int(request.args.get("year") or today.year)
        month_number = int(request.args.get("month") or today.month)
        start, end = calendar_month_bounds(year, month_number)
    except (TypeError, ValueError):
        year, month_number = today.year, today.month
        start, end = field_month_bounds(today)
    try:
        requested_day = int(request.args.get("day")) if request.args.get("day") else None
        selected = date(year, month_number, requested_day) if requested_day else None
    except (TypeError, ValueError):
        selected = None
    if selected is None or not (start <= selected <= end):
        selected = today if start <= today <= end else start
    view = assemble_field_schedule(
        organization.id,
        worker_user_id=current_user.id,
        window_start=start,
        window_end=end,
        scope=FIELD_SCOPE_WORKER,
        today=today,
    )
    work_dates = {day["date"] for day in view["days"] if day["cards"]}
    selected_day = next(day for day in view["days"] if day["date"] == selected)
    prev_year, prev_month = field_adjacent_month(year, month_number, -1)
    next_year, next_month = field_adjacent_month(year, month_number, 1)
    return render_template(
        "field/month.html",
        view=view,
        actor_name=current_user.display_name,
        calendar_year=year,
        calendar_month=month_number,
        month_title=field_month_title(year, month_number),
        weekday_headings=field_calendar_weekday_headings(),
        calendar_weeks=field_month_calendar(
            year=year,
            month=month_number,
            today=today,
            selected=selected,
            work_dates=work_dates,
        ),
        selected_day=selected_day,
        selected_heading=field_today_heading(selected),
        prev_year=prev_year,
        prev_month=prev_month,
        next_year=next_year,
        next_month=next_month,
    )


@field_bp.route("/schedule/today")
def schedule_today():
    return redirect(url_for("field.today"), code=302)


@field_bp.route("/company-today")
def company_today():
    organization = _organization()
    today = local_today()
    return render_template(
        "field/company_today.html",
        view=_restrict_view(assemble_field_schedule(
            organization.id,
            window_start=today,
            window_end=today,
            scope=FIELD_SCOPE_COMPANY,
            today=today,
        ), organization),
        actor_name=current_user.display_name,
    )


@field_bp.route("/workflow")
def workflow():
    """The simplified Field workflow (Joel, 21 Oct 2026): the crew's day from the governed workflow definition.
    No office, financial or administrative destinations. Links use the job confirmed on Field, if any."""
    from app.workflow_map import definition as WD
    from app.workflow_map.build import build as build_map
    from app.workflow_map.pages import field_viewer

    organization = _organization()
    viewer = field_viewer(_confirmed_operating_project(organization))
    wf = build_map(WD.MAP_FIELD, viewer, current=request.args.get("stage"), stage_endpoint="field.workflow")
    return render_template("field/workflow.html", wf=wf)


@field_bp.route("/projects")
def projects():
    organization = _organization()
    rows = _visible_projects(organization)
    operating = _confirmed_operating_project(organization)
    return render_template(
        "field/projects.html",
        projects=rows,
        confirmed_id=operating.id if operating is not None else None,
    )


@field_bp.route("/projects/<int:project_id>", methods=["GET", "POST"])
def project_confirm(project_id):
    organization = _organization()
    project = _project_or_redirect(organization, project_id)
    if project is None:
        return redirect(url_for("field.projects"), code=302)
    if request.method == "POST":
        if not _set_confirmed_project(organization.id, project.id):
            flash(PROJECT_CLOSED_FLASH, "error")
            return redirect(url_for("field.projects"), code=302)
        nxt = (request.form.get("next") or "").strip()
        if nxt == "capture":
            return redirect(
                url_for("field.capture", project_id=project.id), code=302
            )
        if nxt == "time":
            return redirect(
                url_for("field.time_entry", project_id=project.id), code=302
            )
        quick = {"extra_work": "field.extra_work", "materials": "field.materials", "delivery": "field.deliveries",
                 "job_update": "field.job_update"}
        if nxt in quick:  # the Field quick actions (Magnificent Seven): confirm the job and open the action
            return redirect(url_for(quick[nxt], project_id=project.id), code=302)
        return redirect(url_for("field.today"), code=302)
    operating = _confirmed_operating_project(organization)
    recent = _recent_cards(organization.id, project.id) if _project_is_active(project) else []
    return render_template(
        "field/projects.html",
        projects=[project],
        confirm_project=project,
        confirmed_id=operating.id if operating is not None else None,
        recent=recent,
        wanted=_take_wanted(project.id),
    )


@field_bp.route("/projects/<int:project_id>/capture", methods=["GET"])
def capture(project_id):
    organization = _organization()
    project = _project_or_redirect(organization, project_id)
    if project is None:
        return redirect(url_for("field.projects"), code=302)
    if not _project_is_active(project) or not _is_confirmed_operating(
        organization, project.id
    ):
        _remember_wanted(project.id, "capture")
        return redirect(url_for("field.project_confirm", project_id=project.id), code=302)
    return render_template(
        "field/capture.html",
        project=project,
        actor_name=current_user.display_name,
    )


@field_bp.route("/projects/<int:project_id>/extra-work", methods=["GET", "POST"])
def extra_work(project_id):
    organization = _organization()
    project = _project_or_redirect(organization, project_id)
    if project is None:
        return redirect(url_for("field.projects"), code=302)
    is_active = _project_is_active(project)
    if request.method == "POST":
        if is_active and not _is_confirmed_operating(organization, project.id):
            return redirect(
                url_for("field.project_confirm", project_id=project.id), code=302
            )
    elif not is_active or not _is_confirmed_operating(organization, project.id):
        _remember_wanted(project.id, "extra_work")
        return redirect(url_for("field.project_confirm", project_id=project.id), code=302)
    if request.method == "POST":
        # Magnificent Seven (25 Oct 2026): the same extra-work activity as before (work_scope.create_extra_work),
        # with who asked for it, the date and photos kept on its report for the office's change order.
        from app.services.extra_work_reports import report as report_extra_work
        from app.services.field_operations import FieldOperationError

        try:
            report_extra_work(project, current_user, request.form, request.files.getlist("photos"))
            flash("Extra work recorded. The office reviews it; nothing is charged to the customer until a change "
                  "order is approved.", "success")
            return redirect(url_for("field.today"), code=302)
        except (FieldOperationError, WorkScopeError, ValueError) as exc:
            db.session.rollback()
            flash(
                str(exc) if isinstance(exc, (WorkScopeError, FieldOperationError)) else "Describe the extra work.",
                "error",
            )
    elements = list_project_work_elements(project.id, organization_id=organization.id)
    return render_template(
        "field/extra_work.html",
        project=project,
        elements=elements,
        actor_name=current_user.display_name,
        today=local_today().isoformat(),
    )


def _optional_int(value):
    raw = (value or "").strip() if value is not None else ""
    if raw == "":
        return None
    return int(raw)


def _posted_activity_id(organization_id: str, project_id: int):
    """The work for this time. A work item scheduled as a whole (Scheduled today) posts only the work
    item: its single work is used; with several, the person is asked to choose (22 Oct 2026)."""
    activity_id = _optional_int(request.form.get("project_work_activity_id"))
    if activity_id is not None:
        return activity_id
    element_id = _optional_int(request.form.get("project_work_element_id"))
    if element_id is None or (request.form.get("extra_work_description") or "").strip():
        return 0
    for group in list_time_work_choices(project_id, organization_id=organization_id):
        if group["element"].id == element_id:
            if len(group["activities"]) == 1:
                return group["activities"][0].id
            raise TimeEntryError(f"Choose the work you did on {group['element'].display_name}.")
    return 0


@field_bp.route("/time")
def my_time():
    organization = _organization()
    entries = recent_worker_time(
        worker_user_id=current_user.id,
        organization_id=organization.id,
    )
    project = _confirmed_operating_project(organization)
    if is_company_time_project(project):
        project = None
    company_project = _active_company_project(organization.id)
    returned = returned_time_for_worker(worker_user_id=current_user.id, organization_id=organization.id)
    shown = {entry.id for entry in entries}
    # A returned entry always shows, however old, so it can be fixed (22 Oct 2026).
    entries = [entry for entry in returned if entry.id not in shown] + list(entries)
    return render_template(
        "field/my_time.html",
        rows=[time_entry_presentation(entry) for entry in entries],
        project=project,
        company_project=company_project,
        returned_count=len(returned),
        week=worker_time_totals(worker_user_id=current_user.id, organization_id=organization.id),
        banked=_banked_card(organization.id),
        actor_name=current_user.display_name,
    )


@field_bp.route("/banked-hours")
def banked_hours():
    """The person's own banked-hours ledger: balance, this week, earned, taken, adjustments. Hours only."""
    from app.services.banked_hours import worker_summary

    organization = _organization()
    return render_template("field/banked_hours.html", summary=worker_summary(organization.id, current_user.id),
                           actor_name=current_user.display_name)


@field_bp.route("/projects/<int:project_id>/time", methods=["GET", "POST"])
def time_entry(project_id):
    organization = _organization()
    project = _project_or_redirect(organization, project_id)
    if project is None:
        return redirect(url_for("field.projects"), code=302)
    company_time = is_company_time_project(project)
    # A missing or stale correction must never fall through to a new submission.
    from app.models.time_entry import TIME_STATUS_RETURNED

    keys = request.args.getlist("returned_id") + request.form.getlist("returned_id")
    returned = None
    returned_id = None
    if keys or "seen_revision" in request.form:
        if (len(set(keys)) == 1 and keys[0].isascii() and keys[0].isdigit()
                and len(keys[0]) <= 19 and 0 < int(keys[0]) < 2**63):
            returned_id = int(keys[0])
            try:
                returned = get_time_entry(returned_id, organization_id=organization.id)
            except TimeEntryNotFoundError:
                pass
        if (returned is None or returned.worker_user_id != current_user.id
                or returned.project_id != project.id or returned.status != TIME_STATUS_RETURNED):
            flash("This correction is no longer available. Open My time to check your hours.", "error")
            return redirect(url_for("field.my_time"), code=303 if request.method == "POST" else 302)
    if not company_time:
        # Shop time does not change which job the person is on today.
        _set_confirmed_project(organization.id, project.id)
    if request.method == "POST":
        try:
            if returned is not None:
                entry = resubmit_time(
                    time_entry_id=returned.id,
                    hours=request.form.get("hours"),
                    work_date=request.form.get("work_date"),
                    project_work_activity_id=_posted_activity_id(organization.id, project.id),
                    worker_note=request.form.get("worker_note"),
                    organization_id=organization.id,
                    seen_revision=request.form.get("seen_revision", ""),
                )
            else:
                entry = submit_time(
                    project_id=project.id,
                    project_work_activity_id=_posted_activity_id(organization.id, project.id),
                    hours=request.form.get("hours"),
                    work_date=request.form.get("work_date"),
                    worker_note=request.form.get("worker_note"),
                    extra_work_description=request.form.get("extra_work_description"),
                    extra_work_element_id=_optional_int(
                        request.form.get("extra_work_element_id")
                    ),
                    extra_work_element_name=request.form.get("extra_work_element_name"),
                    organization_id=organization.id,
                )
            if not company_time:
                session[LAST_TIME_ELEMENT_SESSION_KEY] = entry.project_work_element_id
            if getattr(entry, "replayed", False):
                flash("That time was already sent a moment ago. Nothing was recorded twice.", "success")
            else:
                flash("Time sent again for approval." if returned is not None else "Time sent for approval.", "success")
            return redirect(url_for("field.my_time"), code=302)
        except (TimeEntryError, TimeEntryForbiddenError, TypeError, ValueError) as exc:
            flash(
                str(exc) if isinstance(exc, TimeEntryError) else "Check the hours and work.",
                "error",
            )
    choices = list_time_work_choices(project.id, organization_id=organization.id)
    recent_ids = recent_worker_activities(
        worker_user_id=current_user.id,
        project_id=project.id,
        organization_id=organization.id,
    )
    last_element_id = None if company_time else session.get(LAST_TIME_ELEMENT_SESSION_KEY)
    if company_time and len(choices) == 1:
        last_element_id = choices[0]["element"].id
    if returned is not None:
        last_element_id = returned.project_work_element_id
    work_date = returned.work_date if returned is not None else local_today()
    # Only offer work the time service can accept for this project.
    available = {group["element"].id: {a.id for a in group["activities"]} for group in choices}
    # A returned entry must always display its authoritative version after a conflict.
    draft = request.form if request.method == "POST" and returned_id is None else {}
    if draft:
        last_element_id = _optional_int(draft.get("project_work_element_id"))
    suggestions = [
        row
        for row in suggest_time_attribution(
            organization.id,
            current_user.id,
            work_date,
        )
        if row["project_id"] == project.id and row["element_id"] in available
        and (not row["activity_id"] or row["activity_id"] in available[row["element_id"]])
    ]
    return render_template(
        "field/time.html",
        draft=draft,
        project=project,
        choices=choices,
        recent_activity_ids=recent_ids,
        last_element_id=last_element_id,
        returned=returned,
        returned_revision=time_revision(returned) if returned is not None else "",
        suggestions=[] if company_time else suggestions,
        company_time=company_time,
        today=local_today().isoformat(),
        actor_name=current_user.display_name,
    )


# ------------------------------------------------------------------ job documents for crew (21 Oct 2026)


@field_bp.route("/projects/<int:project_id>/drawings")
def drawings(project_id):
    """Read-only drawings and plans for a job the person may see (crew: only assigned jobs). No costs."""
    from app.models.construction_drawing import ConstructionDrawingSet
    from app.plan_intelligence.services import list_plan_documents

    organization = _organization()
    project = _project_or_redirect(organization, project_id)
    if project is None:
        return redirect(url_for("field.projects"), code=302)
    sets = (ConstructionDrawingSet.query.filter_by(organization_id=organization.id, project_id=project.id)
            .order_by(ConstructionDrawingSet.drawing_revision.desc()).all())
    plans = [d for d in list_plan_documents(project.id) if (d.content_type or "").endswith("pdf")]
    return render_template("field/drawings.html", project=project, sets=sets, plans=plans)


@field_bp.route("/projects/<int:project_id>/drawings/<int:set_id>.pdf")
def drawing_pdf(project_id, set_id):
    from app.models.construction_drawing import ConstructionDrawingSet

    organization = _organization()
    project = _project_or_redirect(organization, project_id)
    if project is None:
        abort(404)
    record = ConstructionDrawingSet.query.filter_by(id=set_id, organization_id=organization.id, project_id=project.id).first()
    if record is None:
        abort(404)
    return send_file(BytesIO(record.pdf_bytes), mimetype="application/pdf", as_attachment=False,
                     download_name=f"{project.name}-drawings-rev{record.drawing_revision}.pdf")


@field_bp.route("/projects/<int:project_id>/plans/<int:document_id>.pdf")
def plan_pdf(project_id, document_id):
    from app.plan_intelligence.services import PlanIntelligenceServiceError, get_plan_document, open_plan_document_file

    organization = _organization()
    project = _project_or_redirect(organization, project_id)
    document = get_plan_document(project.id, document_id) if project is not None else None
    if document is None or not (document.content_type or "").endswith("pdf"):
        abort(404)
    try:
        path = open_plan_document_file(document)
    except PlanIntelligenceServiceError:
        abort(404)
    return send_file(path, mimetype="application/pdf", as_attachment=False, download_name=document.original_filename)


@field_bp.route("/text-messages", methods=["GET", "POST"])
def text_messages():
    """Schedule texts (SMS notices, 22 Oct 2026): the signed-in person's own mobile number and consent only."""
    from app.routes.sms_notifications import field_settings_view

    return field_settings_view()


@field_bp.route("/text-messages/setup", methods=["POST"])
def text_messages_setup():
    """The answer to the one-time schedule-texts question shown when a worker first opens Field (22 Oct 2026)."""
    from app.routes.sms_notifications import field_setup_answer_view

    return field_setup_answer_view()


# The Magnificent Seven Field quick actions (25 Oct 2026) register their pages on field_bp.
from app.routes import field_operations  # noqa: E402,F401
