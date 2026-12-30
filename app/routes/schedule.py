"""FG-035 SCH-A Company Schedule and form editing.

Projects owns Schedule. Hub is a project-filtered view of the same service.
"""

from datetime import date, timedelta
from app.services.local_time import local_today

import uuid

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.services.appointments import (
    AppointmentError,
    AppointmentNotFoundError,
    ReusedFormError,
    StaleAppointmentError,
    appointment_revision,
    AppointmentPermissionError,
    calendar_rows,
    can_manage,
    can_see_details,
    cancel_appointment,
    create_appointment,
    get_appointment,
    requested_hour,
    list_clients,
    list_people,
    read_form,
    time_grid,
    type_choices,
    update_appointment,
)
from app.services.home_planning import assemble_home_planning, scroll_month_bounds
from app.services.organizations import get_current_organization
from app.services.schedule import (
    ScheduleError,
    ScheduleNotFoundError,
    assemble_schedule,
    assign_crew,
    assign_user,
    create_schedule_item,
    create_work_dependency,
    get_schedule_item,
    list_assignable_crews,
    list_assignable_people,
    list_item_assignments,
    list_schedule_work_choices,
    retire_schedule_item,
    retire_work_dependency,
    schedule_activity_with_element_adjustment,
    shift_project_schedule,
    unassign_assignment,
    update_schedule_window,
    active_element_schedule_item,
)
from app.services.shared_api import list_current_operating_projects

schedule_bp = Blueprint("schedule", __name__, url_prefix="/schedule")

MONTHS_BACK, MONTHS_AHEAD = 3, 12  # scrolling month view (Joel, 20 Oct 2026: at least a year out)
# Shorter month rows (Joel, 23 Oct 2026): a busy day shows two entries and "+N more", which opens the day.
MONTH_VISIBLE_ENTRIES = 2

# G7 (Joel, 21 Oct 2026): only office users with scheduling authority (office members, so the owner and
# System Administrators) create, move or retire scheduled work, assignments, dependencies and business
# appointments. A field-only member never does, whatever reaches this blueprint. Reading stays as it is.
SCHEDULE_WRITE_ENDPOINTS = frozenset(
    {
        "schedule.new_item",
        "schedule.edit_item",
        "schedule.create_assignment",
        "schedule.remove_assignment",
        "schedule.retire",
        "schedule.shift_project",
        "schedule.confirm_start_date",
        "schedule.create_dependency",
        "schedule.retire_dependency",
        "schedule.new_appointment",
        "schedule.edit_appointment",
        "schedule.cancel_appointment_route",
    }
)


@schedule_bp.before_request
def _require_scheduling_authority():
    if request.endpoint in SCHEDULE_WRITE_ENDPOINTS:
        from app.services.access_domains import require_office_scheduling_authority

        return require_office_scheduling_authority()
    return None


def _flash_delivery_proposals():
    """Tell the office when moving work proposed new dates for linked supplier deliveries."""
    from flask import g

    count = getattr(g, "schedule_delivery_proposals", 0)
    if count:
        flash(f"{count} supplier delivery change{'' if count == 1 else 's'} drafted for the new date. Nothing is "
              "sent to the supplier until you send it from the project's schedule planning page; until then the "
              "agreed delivery stands.", "success")
    for message in getattr(g, "schedule_delivery_attention", []):
        flash(message, "error")


def _flash_text_notices():
    """Tell the office that affected workers will get a schedule text (Joel, 22 Oct 2026)."""
    try:
        from app.services.crew_notices import coalesce_seconds, waiting_count

        if waiting_count(_org().id):
            minutes = max(1, round(coalesce_seconds() / 60))
            flash(f"Workers on this work who agreed to texts get one text about it in about {minutes} minute"
                  f"{'' if minutes == 1 else 's'} (see Text notices on the calendar).", "success")
    except Exception:  # a notice line never breaks the schedule page
        pass


def _org():
    return get_current_organization()


def _optional_int(value):
    raw = (value or "").strip()
    if not raw:
        return None
    return int(raw)


def _optional_date(value):
    raw = (value or "").strip()
    if not raw:
        return None
    return date.fromisoformat(raw)


def _return_after_item(item):
    nxt = (request.values.get("next") or "").strip()
    if nxt == "hub":
        return url_for("projects.view_project", id=item.project_id) + "#hub-schedule"
    return url_for("schedule.company", project_id=item.project_id)


def _schedule_cancel_url(*, project_id=None, next_view=""):
    if next_view == "hub" and project_id:
        return url_for("projects.view_project", id=project_id) + "#hub-schedule"
    if project_id:
        return url_for("schedule.company", project_id=project_id)
    return url_for("schedule.company")


@schedule_bp.route("")
def company():
    organization = _org()
    today = local_today()
    def unavailable_project():
        return render_template("errors/recovery.html", title="Project unavailable",
                               guidance="Choose an available project from your calendar.",
                               destination=url_for("schedule.company"), action="Open calendar"), 400

    try:
        project_id = _optional_int(request.args.get("project_id"))
    except ValueError:
        return unavailable_project()
    if project_id is not None and not 0 < project_id < 2**63:
        return unavailable_project()

    def invalid_date():
        scope = request.args.get("scope")
        return render_template("errors/recovery.html", title="Choose another date",
                               guidance="The calendar cannot show that date. Try a different month.",
                               destination=url_for("schedule.company", project_id=project_id,
                                                   scope=scope if scope in ("mine", "company") else None),
                               action="Back to this month"), 400

    try:
        window_start = _optional_date(request.args.get("from")) or today
        window_end = _optional_date(request.args.get("to")) or (today + timedelta(days=41))
    except ValueError:
        return invalid_date()
    try:
        view = assemble_schedule(
            organization.id,
            project_id=project_id,
            window_start=window_start,
            window_end=window_end,
            include_activities=False,
            include_conflicts=True,
        )
    except ScheduleNotFoundError:
        return unavailable_project()
    except ScheduleError:
        return invalid_date()
    # Business appointments (Joel, 19 Oct 2026) for the whole month grid the page can show.
    year, month = request.args.get("year", type=int), request.args.get("month", type=int)
    selected_day_arg = request.args.get("day", type=int)
    try:  # "Go to a date" (the calendar button between the arrows)
        go_to = _optional_date(request.args.get("date"))
    except ValueError:
        return invalid_date()
    if go_to is not None:
        year, month, selected_day_arg = go_to.year, go_to.month, go_to.day
    grid_year, grid_month = (year or today.year), (month or today.month)
    if not 1 <= grid_month <= 12 or not 2 <= grid_year <= 9998:
        return invalid_date()
    # Month view scrolls from 3 months back to 12 ahead (Joel, 20 Oct 2026: build schedules are long); week and day keep one month.
    month_scroll = request.args.get("view") not in ("week", "day")
    months_before, months_after = (MONTHS_BACK, MONTHS_AHEAD) if month_scroll else (0, 0)
    grid_start, grid_end = scroll_month_bounds(grid_year, grid_month, months_before, months_after)
    # My Calendar | Company Calendar (Joel, 19 Oct 2026): everyone opens their own; every office
    # member may switch to the company view.
    # A project's own calendar (project filter, e.g. from the Project Hub or Cal) is the company
    # view of that project unless "mine" is asked for.
    requested_scope = request.args.get("scope")
    if requested_scope in ("company", "mine"):
        scope = requested_scope
    else:
        scope = "company" if project_id is not None else "mine"
    mine = scope == "mine"
    appointment_rows = calendar_rows(organization.id, grid_start, grid_end, current_user, project_id=project_id, mine=mine)
    calendar = assemble_home_planning(
        organization.id,
        year=year,
        month=month,
        selected_day=selected_day_arg,
        today=today,
        viewer=current_user,
        project_id=project_id,
        appointments=appointment_rows,
        mine_user_id=int(current_user.id) if mine else None,
        months_before=months_before,
        months_after=months_after,
        visible_lanes=MONTH_VISIBLE_ENTRIES,
    )
    # Month / Week / Day (Joel, 18 Oct 2026). No choice = month on a computer, week list on a phone.
    calendar_view = request.args.get("view") if request.args.get("view") in ("month", "week", "day") else ""
    calendar_keep = {
        "from": view["window_start"].isoformat(),
        "to": view["window_end"].isoformat(),
    }
    if project_id is not None:
        calendar_keep["project_id"] = project_id
    if not mine:
        calendar_keep["scope"] = "company"
    elif project_id is not None:
        calendar_keep["scope"] = "mine"
    # Hourly Day and Week (Joel, 20 Oct 2026): all 24 hours, scrolling; ?hours= opens at that hour.
    asked_hour = requested_hour(request.args.get("hours"))
    if asked_hour is not None:
        calendar_keep["hours"] = asked_hour
    grid_days = [calendar["selected"]] if calendar_view == "day" else calendar["week_dates"]
    hour_grid = time_grid(grid_days, appointment_rows, asked_hour) if calendar_view in ("day", "week") else None
    period_title = _period_title(calendar, calendar_view)
    from app.presentation.schedule_categories import legend

    # Print (Joel, 23 Oct 2026): the form opens on the period on screen.
    if calendar_view == "day":
        print_from = print_to = calendar["selected"]
    elif calendar_view == "week":
        print_from, print_to = calendar["week_dates"][0], calendar["week_dates"][-1]
    else:
        print_from = date(calendar["year"], calendar["month"], 1)
        print_to = date(calendar["year"] + (calendar["month"] == 12), calendar["month"] % 12 + 1, 1) - timedelta(days=1)

    return render_template(
        "schedule/company.html",
        view=view,
        calendar=calendar,
        calendar_keep=calendar_keep,
        calendar_view=calendar_view,
        category_legend=legend(),
        projects=list_current_operating_projects(organization.id),
        selected_project_id=project_id,
        hour_grid=hour_grid,
        period_title=period_title,
        scope=scope,
        scope_keep={k: v for k, v in calendar_keep.items() if k != "scope"},
        day_columns=_day_columns(calendar, grid_days) if hour_grid else [],
        month_edges=_month_edges(calendar) if month_scroll else None,
        print_from=print_from,
        print_to=print_to,
    )


PRINT_MAX_DAYS = 92  # about three months on one printout


def _print_range(raw_from, raw_to):
    """(start, end, message). Plain-language message when the dates cannot be printed."""
    raw_from, raw_to = (raw_from or "").strip(), (raw_to or "").strip()
    if not raw_from or not raw_to:
        return None, None, "Choose both a From date and a To date."
    try:
        start, end = date.fromisoformat(raw_from), date.fromisoformat(raw_to)
    except ValueError:
        return None, None, "Enter the dates as year-month-day, for example 2026-10-23."
    if start > end:
        return start, end, "The From date must be on or before the To date."
    if (end - start).days + 1 > PRINT_MAX_DAYS:
        return start, end, f"You can print up to {PRINT_MAX_DAYS} days (about three months) at a time. Choose a shorter range."
    return start, end, None


@schedule_bp.route("/print")
def print_calendar():
    """Print the calendar from one date to another (Joel, 23 Oct 2026). The same entries, scope (My
    Calendar or Company Calendar) and project filter as the calendar page, for the signed-in person's
    own company only."""
    from app.services.home_planning import calendar_print_days

    organization = _org()
    today = local_today()
    invalid_project = False
    try:
        project_id = _optional_int(request.args.get("project_id"))
    except (TypeError, ValueError):
        invalid_project = True
        project_id = None
    requested_scope = request.args.get("scope")
    if requested_scope in ("company", "mine"):
        scope = requested_scope
    else:
        scope = "company" if project_id is not None else "mine"
    mine = scope == "mine"
    project_name = ""
    if project_id is not None:
        from app.models import Project

        project = Project.query.filter_by(id=project_id, organization_id=organization.id).first()
        if project is None:  # another company's project, or none: never widen, never reveal
            invalid_project = True
            project_id = None
        else:
            project_name = project.name

    asked = "from" in request.args or "to" in request.args
    week_start = today - timedelta(days=today.weekday())
    start, end, message = _print_range(request.args.get("from"), request.args.get("to"))
    days = []
    if asked and message is None and not invalid_project:
        appointment_rows = calendar_rows(organization.id, start, end, current_user, project_id=project_id, mine=mine)
        days = calendar_print_days(
            organization.id, start, end,
            appointments=appointment_rows,
            project_id=project_id,
            mine_user_id=int(current_user.id) if mine else None,
        )
    form_from = request.args.get("from") or week_start.isoformat()
    form_to = request.args.get("to") or (week_start + timedelta(days=6)).isoformat()
    back = {"scope": "company" if not mine else ("mine" if project_id is not None else None)}
    if project_id is not None:
        back["project_id"] = project_id
    if start is not None and message is None:
        back.update(year=start.year, month=start.month, day=start.day)
    return render_template(
        "schedule/print.html",
        scope=scope,
        scope_label="My Calendar" if mine else "Company Calendar",
        project_id=project_id,
        project_name=project_name,
        invalid_project=invalid_project,
        message=message if asked else None,
        start=start if asked and message is None and not invalid_project else None,
        end=end if asked and message is None and not invalid_project else None,
        days=days,
        form_from=form_from,
        form_to=form_to,
        printed_on=today,
        max_days=PRINT_MAX_DAYS,
        back_url=url_for("schedule.company", **{k: v for k, v in back.items() if v is not None}),
    ), (400 if invalid_project or (asked and message) else 200)


def _month_edges(calendar):
    """Where "Earlier months" / "Later months" open: the first and last month of the scroll."""
    def shift(months):
        index = calendar["year"] * 12 + calendar["month"] - 1 + months
        return {"year": index // 12, "month": index % 12 + 1}
    return {"earlier": shift(-MONTHS_BACK), "later": shift(MONTHS_AHEAD)}


def _period_title(calendar, calendar_view):
    """Monday, October 19, 2026 · Oct 19 – 25, 2026 · October 2026."""
    selected = calendar["selected"]
    if calendar_view == "day":
        return f"{selected.strftime('%A, %B')} {selected.day}, {selected.year}"
    if calendar_view == "week":
        # Short month names (23 Oct 2026) so the week title shares the top row with Mon–Fri / Full week.
        first, last = calendar["week_dates"][0], calendar["week_dates"][-1]
        if first.month == last.month:
            return f"{first.strftime('%b')} {first.day} – {last.day}, {last.year}"
        if first.year == last.year:
            return f"{first.strftime('%b')} {first.day} – {last.strftime('%b')} {last.day}, {last.year}"
        return f"{first.strftime('%b')} {first.day}, {first.year} – {last.strftime('%b')} {last.day}, {last.year}"
    return calendar["month_label"]


def _day_columns(calendar, grid_days):
    """Construction work and deliveries for each grid day (they have dates, not times)."""
    by_date = {day["date"]: day for day in calendar["week_days"]}
    columns = []
    for day in grid_days:
        info = by_date.get(day) or {"entries": calendar["day_entries"], "today": day == calendar["today"]}
        columns.append({
            "date": day,
            "label": day.strftime("%a") + " " + str(day.day),
            "today": day == calendar["today"],
            "selected": day == calendar["selected"],
            "work": [e for e in info["entries"] if e["kind"] in ("work", "delivery")],
        })
    return columns


@schedule_bp.route("/items/new", methods=["GET", "POST"])
def new_item():
    organization = _org()
    projects = list_current_operating_projects(organization.id)
    next_view = (request.args.get("next") or request.form.get("next") or "").strip()
    try:
        query_project_id = _optional_int(request.args.get("project_id"))
        project_id = query_project_id
        if project_id is None:
            project_id = _optional_int(request.form.get("project_id"))
    except (TypeError, ValueError):
        flash("Choose a project.", "error")
        return redirect(url_for("schedule.new_item"))
    lock_project = query_project_id is not None
    choices = []
    if project_id:
        try:
            choices = list_schedule_work_choices(project_id, organization_id=organization.id)
        except (ScheduleError, ScheduleNotFoundError) as exc:
            flash(str(exc), "error")
            return redirect(url_for("schedule.new_item"))
    if request.method == "POST":
        confirm_element = (request.form.get("confirm_element_adjustment") or "").strip() == "1"
        try:
            posted_id = _optional_int(request.form.get("project_id"))
            if lock_project and posted_id != query_project_id:
                raise ScheduleError("That work item does not belong to this project.")
            write_project_id = query_project_id if lock_project else posted_id
            activity_id = _optional_int(request.form.get("project_work_activity_id"))
            element_id = _optional_int(request.form.get("project_work_element_id"))
            if not write_project_id or not element_id:
                raise ScheduleError("Choose the project and work item.")
            if activity_id and confirm_element:
                schedule_activity_with_element_adjustment(
                    project_id=write_project_id,
                    project_work_element_id=element_id,
                    project_work_activity_id=activity_id,
                    activity_scheduled_start=request.form.get("scheduled_start"),
                    activity_scheduled_end=request.form.get("scheduled_end"),
                    element_scheduled_start=request.form.get("element_scheduled_start")
                    or request.form.get("scheduled_start"),
                    element_scheduled_end=request.form.get("element_scheduled_end")
                    or request.form.get("scheduled_end"),
                    organization_id=organization.id,
                )
            else:
                create_schedule_item(
                    project_id=write_project_id,
                    project_work_element_id=element_id,
                    project_work_activity_id=activity_id,
                    scheduled_start=request.form.get("scheduled_start"),
                    scheduled_end=request.form.get("scheduled_end"),
                    organization_id=organization.id,
                )
            flash("Schedule saved.", "success")
            if next_view == "hub":
                return redirect(
                    url_for("projects.view_project", id=write_project_id) + "#hub-schedule"
                )
            return redirect(url_for("schedule.company", project_id=write_project_id))
        except (TypeError, ValueError):
            flash("Choose the project and work item again.", "error")
        except (ScheduleError, ScheduleNotFoundError) as exc:
            flash(str(exc), "error")
    return render_template(
        "schedule/item_form.html",
        item=None,
        draft=request.form,
        projects=projects,
        selected_project_id=project_id,
        choices=choices,
        confirm_element=False,
        parent_item=None,
        lock_project=lock_project,
        next_view=next_view,
        cancel_url=_schedule_cancel_url(project_id=project_id, next_view=next_view),
    )


@schedule_bp.route("/items/<int:item_id>", methods=["GET", "POST"])
def edit_item(item_id):
    organization = _org()
    try:
        item = get_schedule_item(item_id, organization_id=organization.id)
    except ScheduleNotFoundError as exc:
        flash(str(exc), "error")
        return redirect(url_for("schedule.company"))
    parent_item = None
    if item.project_work_activity_id:
        parent_item = active_element_schedule_item(
            item.project_work_element_id, organization_id=organization.id
        )

    from app.services import stale_edit as SE

    def _basis_values(it, parent):
        return {"scheduled_start": it.scheduled_start.isoformat(), "scheduled_end": it.scheduled_end.isoformat(),
                "element_scheduled_start": parent.scheduled_start.isoformat() if parent else "",
                "element_scheduled_end": parent.scheduled_end.isoformat() if parent else ""}

    if request.method == "POST":
        from app.services.company_claim import claim_company

        from app import db

        claim_company(organization.id)  # two tabs saving at once take turns
        db.session.refresh(item)
        if parent_item is not None:
            db.session.refresh(parent_item)
        form = request.form
        basis = SE.read_basis(request.form.get("form_basis"))
        if basis is not None:
            current = _basis_values(item, parent_item)
            mine = {k: (request.form.get(k) or "") for k in current}
            merged, clashes = SE.merge(basis, mine, current)
            if clashes:
                db.session.rollback()
                names = {"scheduled_start": "start date", "scheduled_end": "end date",
                         "element_scheduled_start": "work item start", "element_scheduled_end": "work item end"}
                flash("Someone changed this schedule while you had it open, so nothing was saved. Changed meanwhile: "
                      + "; ".join(f"{names[c]} is now {current[c] or 'blank'}" for c in clashes)
                      + ". Check the dates below and make your change again.", "error")
                return render_template(
                    "schedule/item_form.html", item=item, parent_item=parent_item, projects=[], selected_project_id=item.project_id,
                    choices=[], confirm_element=bool(item.project_work_activity_id), form_basis=SE.basis_of(current),
                    assignments=list_item_assignments(item.id, organization_id=organization.id),
                    people=list_assignable_people(organization.id), crews=list_assignable_crews(organization.id),
                    next_view=request.args.get("next") or request.form.get("next") or "company", cancel_url=_return_after_item(item)), 409
            form = request.form.copy()
            for field, value in merged.items():
                if value or field in form:
                    form[field] = value
        confirm_element = (form.get("confirm_element_adjustment") or "").strip() == "1"
        try:
            if item.project_work_activity_id and confirm_element:
                schedule_activity_with_element_adjustment(
                    project_id=item.project_id,
                    project_work_element_id=item.project_work_element_id,
                    project_work_activity_id=item.project_work_activity_id,
                    activity_scheduled_start=form.get("scheduled_start"),
                    activity_scheduled_end=form.get("scheduled_end"),
                    element_scheduled_start=form.get("element_scheduled_start")
                    or form.get("scheduled_start"),
                    element_scheduled_end=form.get("element_scheduled_end")
                    or form.get("scheduled_end"),
                    organization_id=organization.id,
                    activity_item_id=item.id,
                )
            else:
                # Decision 1 (30 Oct 2026): a move that impacts other projects' crews is blocking. It becomes a
                # Company Schedule Change Request for the two authorities instead of being applied.
                from app.services import governed_schedule as GS
                from app.services.schedule import parse_schedule_window

                start, end = parse_schedule_window(form.get("scheduled_start"),
                                                   form.get("scheduled_end"))
                if GS.impact_analysis(item, start, end)["blocking"]:
                    try:
                        _applied, change = GS.request_schedule_change(
                            item, new_start=start.isoformat(), new_end=end.isoformat(),
                            reason=form.get("change_reason", ""), user=current_user)
                    except GS.GovernedScheduleError as exc:
                        raise ScheduleError(str(exc)) from exc
                    flash(f"This move affects crews on other projects, so it was not applied. Company Schedule "
                          f"Change Request #{change.id} waits for the project and company schedule authorities.",
                          "error")
                    return redirect(url_for("schedule.planning", project_id=item.project_id))
                update_schedule_window(
                    item.id,
                    scheduled_start=form.get("scheduled_start"),
                    scheduled_end=form.get("scheduled_end"),
                    organization_id=organization.id,
                )
            flash("Schedule updated.", "success")
            _flash_delivery_proposals()
            _flash_text_notices()
            # G8 (schedule review, 19 Oct): "Edit dates" from the Project page returns to the Project page.
            return redirect(_return_after_item(item))
        except (ScheduleError, ScheduleNotFoundError) as exc:
            flash(str(exc), "error")
    return render_template(
        "schedule/item_form.html",
        item=item,
        draft=form if request.method == "POST" else {},
        parent_item=parent_item,
        projects=[],
        selected_project_id=item.project_id,
        choices=[],
        confirm_element=bool(item.project_work_activity_id),
        form_basis=SE.basis_of(_basis_values(item, parent_item)),
        assignments=list_item_assignments(item.id, organization_id=organization.id),
        people=list_assignable_people(organization.id),
        crews=list_assignable_crews(organization.id),
        next_view=request.args.get("next") or request.form.get("next") or "company",
        cancel_url=_return_after_item(item),
    )


@schedule_bp.route("/items/<int:item_id>/assignments", methods=["POST"])
def create_assignment(item_id):
    organization = _org()
    try:
        item = get_schedule_item(item_id, organization_id=organization.id)
        worker_id = _optional_int(request.form.get("worker_user_id"))
        crew_id = _optional_int(request.form.get("crew_id"))
        if worker_id and crew_id:
            raise ScheduleError("Assign a person or a crew, not both.")
        if worker_id:
            assign_user(item.id, worker_user_id=worker_id, organization_id=organization.id)
        elif crew_id:
            assign_crew(item.id, crew_id=crew_id, organization_id=organization.id)
        else:
            raise ScheduleError("Choose a person or a crew.")
        flash("Assignment saved.", "success")
        _flash_text_notices()
        return redirect(_return_after_item(item))
    except ScheduleNotFoundError as exc:
        flash(str(exc), "error")
        return redirect(url_for("schedule.company"))
    except ScheduleError as exc:
        flash(str(exc), "error")
        try:
            item = get_schedule_item(item_id, organization_id=organization.id)
            return redirect(url_for("schedule.edit_item", item_id=item.id))
        except ScheduleNotFoundError:
            return redirect(url_for("schedule.company"))


@schedule_bp.route(
    "/items/<int:item_id>/assignments/<int:assignment_id>/remove",
    methods=["POST"],
)
def remove_assignment(item_id, assignment_id):
    organization = _org()
    try:
        item = unassign_assignment(
            item_id,
            assignment_id,
            organization_id=organization.id,
        )
        flash("Assignment removed.", "success")
        _flash_text_notices()
        return redirect(_return_after_item(item))
    except (ScheduleError, ScheduleNotFoundError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("schedule.company"))


@schedule_bp.route("/items/<int:item_id>/retire", methods=["POST"])
def retire(item_id):
    organization = _org()
    try:
        item = retire_schedule_item(item_id, organization_id=organization.id)
        flash("Schedule retired.", "success")
        _flash_text_notices()
        return redirect(url_for("schedule.company", project_id=item.project_id))
    except (ScheduleError, ScheduleNotFoundError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("schedule.company"))


@schedule_bp.route("/projects/<int:project_id>/shift", methods=["POST"])
def shift_project(project_id):
    organization = _org()
    try:
        days = int((request.form.get("days") or "").strip())
        shift_project_schedule(
            project_id,
            days=days,
            organization_id=organization.id,
        )
        flash("Project schedule moved.", "success")
        _flash_delivery_proposals()
        _flash_text_notices()
    except (TypeError, ValueError):
        flash("Enter how many days to move this project.", "error")
    except (ScheduleError, ScheduleNotFoundError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("schedule.company", project_id=project_id))


@schedule_bp.route("/projects/<int:project_id>/dependencies", methods=["POST"])
def create_dependency(project_id):
    organization = _org()
    nxt = (request.form.get("next") or "").strip()
    try:
        predecessor_id = _optional_int(request.form.get("predecessor_element_id"))
        successor_id = _optional_int(request.form.get("successor_element_id"))
        if not predecessor_id or not successor_id:
            raise ScheduleError("Choose the prior work and the work that comes after it.")
        create_work_dependency(
            project_id=project_id,
            predecessor_element_id=predecessor_id,
            successor_element_id=successor_id,
            organization_id=organization.id,
        )
        flash("Work order saved.", "success")
    except (ScheduleError, ScheduleNotFoundError) as exc:
        flash(str(exc), "error")
    if nxt == "hub":
        return redirect(url_for("projects.view_project", id=project_id) + "#hub-schedule")
    return redirect(url_for("schedule.company", project_id=project_id))


@schedule_bp.route("/dependencies/<int:dependency_id>/retire", methods=["POST"])
def retire_dependency(dependency_id):
    organization = _org()
    nxt = (request.form.get("next") or "").strip()
    try:
        dependency = retire_work_dependency(
            dependency_id, organization_id=organization.id
        )
        flash("Work order removed.", "success")
        project_id = dependency.project_id
    except (ScheduleError, ScheduleNotFoundError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("schedule.company"))
    if nxt == "hub":
        return redirect(url_for("projects.view_project", id=project_id) + "#hub-schedule")
    return redirect(url_for("schedule.company", project_id=project_id))


# ---------------------------------------------------------------------------------------------
# Business appointments (Joel, 19 Oct 2026). Separate from construction scheduling: these routes
# never change project dates, crews, deliveries or work-order rules, and send nothing outside.


def _appointment_return(appt_date, view_name="day"):
    view_name = view_name if view_name in ("day", "week", "month") else "day"
    project_id = _calendar_filter_project()
    asked = request.values.get("scope") or ""
    # "company" always comes back as the company view; "mine" is named only where leaving it out would let a project filter switch
    # the calendar to the company view and hide the person's personal entry.
    scope = "company" if asked == "company" else ("mine" if asked == "mine" and project_id is not None else None)
    return url_for("schedule.company", year=appt_date.year, month=appt_date.month, day=appt_date.day, view=view_name, scope=scope,
                   project_id=project_id)


def _appointment_keep():
    """The calendar context to carry when this page sends the person to another appointment page."""
    asked = request.values.get("scope") or ""
    return {"scope": asked if asked in ("company", "mine") else None, "cal_project": _calendar_filter_project()}


def _calendar_filter_project():
    """The project the calendar was filtered to when the person started, handed back on return so the same view comes back. Only a
    current project of this company counts; anything else is dropped."""
    raw = request.values.get("cal_project")
    try:
        project_id = _optional_int(raw)
    except (TypeError, ValueError):
        return None
    if project_id is None:
        return None
    organization = _org()
    if any(p.id == project_id for p in list_current_operating_projects(organization.id)):
        return project_id
    return None


def _appointment_form_context(organization, **extra):
    return dict(
        types=type_choices(),
        people=list_people(organization.id),
        clients=list_clients(organization.id),
        projects=list_current_operating_projects(organization.id),
        revision_for=appointment_revision,
        posted_revision=request.form.get("seen_revision") if request.method == "POST" else None,
        submission_token=(request.form.get("submission_token") if request.method == "POST" else None) or uuid.uuid4().hex,
        **extra,
    )


def _prefill_from_query():
    from datetime import datetime as _dt

    day = _optional_date(request.args.get("date")) or local_today()
    start = (request.args.get("start") or "").strip()
    end = ""
    all_day = request.args.get("all_day") == "1"
    if start:
        try:
            begin = _dt.combine(day, _dt.strptime(start, "%H:%M").time())
            end = (begin + timedelta(hours=1)).strftime("%H:%M") if begin.hour < 23 else "23:59"
        except ValueError:
            start = ""
    if not start and not all_day:
        start, end = "09:00", "10:00"
    project_id = None
    try:
        project_id = _optional_int(request.args.get("project_id"))
    except (TypeError, ValueError):
        project_id = None
    if project_id is not None and not any(p.id == project_id for p in list_current_operating_projects(_org().id)):
        project_id = None  # only a current project of this company is carried into a new appointment
    return {
        "title": "", "appointment_type": "GENERAL", "appointment_date": day.isoformat(),
        "all_day": all_day, "start_time": start, "end_time": end, "location": "", "notes": "",
        "visibility": "COMPANY" if request.args.get("scope") == "company" else "PERSONAL",
        "assigned_user_id": getattr(current_user, "id", None),
        "client_id": None, "project_id": project_id, "attendee_user_ids": [],
    }


def _values_from_form():
    form = request.form
    def _int(name):
        try:
            return _optional_int(form.get(name))
        except (TypeError, ValueError):
            return None
    return {
        "title": form.get("title", ""), "appointment_type": form.get("appointment_type", "GENERAL"),
        "appointment_date": form.get("appointment_date", ""), "all_day": bool(form.get("all_day")),
        "start_time": form.get("start_time", ""), "end_time": form.get("end_time", ""),
        "location": form.get("location", ""), "notes": form.get("notes", ""),
        "visibility": (form.get("visibility") or "COMPANY").upper(), "assigned_user_id": _int("assigned_user_id"),
        "client_id": _int("client_id"), "project_id": _int("project_id"),
        "attendee_user_ids": [int(v) for v in form.getlist("attendee_user_ids") if str(v).isdigit()],
    }


def _values_from_appointment(appt):
    return {
        "title": appt.title, "appointment_type": appt.appointment_type,
        "appointment_date": appt.appointment_date.isoformat(), "all_day": bool(appt.all_day),
        "start_time": appt.start_time.strftime("%H:%M") if appt.start_time else "",
        "end_time": appt.end_time.strftime("%H:%M") if appt.end_time else "",
        "location": appt.location or "", "notes": appt.notes or "", "visibility": appt.visibility,
        "assigned_user_id": appt.assigned_user_id, "client_id": appt.client_id, "project_id": appt.project_id,
        "attendee_user_ids": appt.attendee_ids,
    }


@schedule_bp.route("/appointments/new", methods=["GET", "POST"])
def new_appointment():
    organization = _org()
    back = (request.values.get("back") or "day").strip()
    if request.method == "POST":
        try:
            appt = create_appointment(organization.id, read_form(request.form), current_user,
                                      submission_token=request.form.get("submission_token", ""))
        except (AppointmentError, AppointmentPermissionError) as exc:
            flash(str(exc), "error")
            context = _appointment_form_context(organization)
            if isinstance(exc, ReusedFormError):
                context["submission_token"] = uuid.uuid4().hex  # the changes ride on a fresh form, so Save adds another meeting
            return render_template(
                "schedule/appointment_form.html", appointment=None, values=_values_from_form(), back=back,
                cancel_url=_appointment_return(_optional_date_safe(request.form.get("appointment_date")), back),
                **context,
            ), 400
        flash("Appointment added.", "success")
        return redirect(_appointment_return(appt.appointment_date, back))
    values = _prefill_from_query()
    return render_template(
        "schedule/appointment_form.html", appointment=None, values=values, back=back,
        cancel_url=_appointment_return(date.fromisoformat(values["appointment_date"]), back),
        **_appointment_form_context(organization),
    )


def _optional_date_safe(value):
    try:
        return _optional_date(value) or local_today()
    except ValueError:
        return local_today()


@schedule_bp.route("/appointments/<int:appointment_id>", methods=["GET", "POST"])
def edit_appointment(appointment_id):
    organization = _org()
    back = (request.values.get("back") or "day").strip()
    try:
        appt = get_appointment(appointment_id, organization.id)
    except AppointmentNotFoundError:
        abort(404)
    if not can_see_details(appt, current_user):
        abort(404)  # someone else's personal appointment: not shown, not even that it exists
    if request.method == "POST":
        try:
            appt = update_appointment(appointment_id, organization.id, read_form(request.form), current_user,
                                      seen_revision=request.form.get("seen_revision", ""))
        except AppointmentPermissionError as exc:
            flash(str(exc), "error")
            return redirect(_appointment_return(appt.appointment_date, back))
        except StaleAppointmentError as exc:
            flash(str(exc), "error")
            return redirect(url_for("schedule.edit_appointment", appointment_id=appointment_id, back=back, **_appointment_keep()))
        except AppointmentError as exc:
            flash(str(exc), "error")
            return render_template(
                "schedule/appointment_form.html", appointment=appt, values=_values_from_form(), back=back,
                editable=True, details=True, cancel_url=_appointment_return(appt.appointment_date, back),
                **_appointment_form_context(organization),
            ), 400
        flash("Appointment saved.", "success")
        return redirect(_appointment_return(appt.appointment_date, back))
    details = can_see_details(appt, current_user)
    return render_template(
        "schedule/appointment_form.html", appointment=appt,
        values=_values_from_appointment(appt) if details else None, back=back,
        editable=can_manage(appt, current_user), details=details,
        cancel_url=_appointment_return(appt.appointment_date, back),
        **_appointment_form_context(organization),
    )


@schedule_bp.route("/appointments/<int:appointment_id>/cancel", methods=["POST"])
def cancel_appointment_route(appointment_id):
    organization = _org()
    back = (request.values.get("back") or "day").strip()
    try:
        appt = get_appointment(appointment_id, organization.id)
    except AppointmentNotFoundError:
        abort(404)
    if not can_see_details(appt, current_user):
        abort(404)
    try:
        appt = cancel_appointment(appointment_id, organization.id, current_user,
                                  seen_revision=request.form.get("seen_revision", ""))
    except AppointmentNotFoundError:
        abort(404)
    except (AppointmentPermissionError, AppointmentError) as exc:
        flash(str(exc), "error")
        appt = get_appointment(appointment_id, organization.id)
        return redirect(url_for("schedule.edit_appointment", appointment_id=appt.id, back=back, **_appointment_keep()))
    flash("Appointment cancelled.", "success")
    return redirect(_appointment_return(appt.appointment_date, back))


# ---------------------------------------------------------------------------------------------
# Outlook / Google Calendar / Apple Calendar (Joel, 19 Oct 2026).


def _site_base_url() -> str:
    from flask import current_app

    configured = (current_app.config.get("PUBLIC_BASE_URL") or "").strip()
    if configured:
        return configured.rstrip("/")
    root = request.host_url.rstrip("/")
    host = request.host.split(":")[0]
    if root.startswith("http://") and host not in ("localhost", "127.0.0.1"):
        root = "https://" + root[len("http://"):]
    return root


@schedule_bp.route("/appointments/<int:appointment_id>/calendar.ics")
def appointment_calendar_file(appointment_id):
    from flask import Response

    from app.services.appointments import appointment_file

    organization = _org()
    try:
        appt = get_appointment(appointment_id, organization.id)
    except AppointmentNotFoundError:
        abort(404)
    if not can_see_details(appt, current_user):
        abort(404)
    body = appointment_file(appt, _site_base_url())
    response = Response(body, mimetype="text/calendar")
    response.headers["Content-Disposition"] = f'attachment; filename="appointment-{appt.id}.ics"'
    response.headers["Cache-Control"] = "no-store"
    return response


@schedule_bp.route("/calendar-feed", methods=["GET", "POST"])
def calendar_feed_settings():
    from app.services.appointments import active_feed, turn_off_feed, turn_on_feed
    from app.services.calendar_sync import feed_addresses

    organization = _org()
    addresses = None
    if request.method == "POST":
        action = (request.form.get("action") or "").strip()
        if action == "off":
            turn_off_feed(organization.id, current_user)
            flash("Your calendar feed is off. Calendars that used it stop updating.", "success")
            return redirect(url_for("schedule.calendar_feed_settings"))
        if action in ("on", "new"):
            key = turn_on_feed(organization.id, current_user)
            addresses = feed_addresses(_site_base_url(), url_for("calendar_feed.feed", key=key))
    return render_template(
        "schedule/calendar_feed.html",
        feed=active_feed(organization.id, current_user),
        addresses=addresses,
    )


# ---------------------------------------------------------------------------------------------- start date to client
@schedule_bp.route("/projects/<int:project_id>/start-date", methods=["GET", "POST"])
def confirm_start_date(project_id):
    """Joel, 21 Dec 2026: nothing goes to the client by itself. Ben confirms the date and sends it from here."""
    from app.models import Project
    from app.services import start_date_confirmation as SD

    organization = _org()
    project = Project.query.filter_by(id=project_id, organization_id=organization.id).first_or_404()
    pending = SD.pending_start_date(project.id, organization.id)
    copied = SD.copied_addresses(organization.id, pending["email"]) if pending else ()
    if request.method == "POST":
        if pending is None:
            flash("There is no new start date to send for this project.", "success")
            return redirect(url_for("schedule.planning", project_id=project.id))
        if pending.get("sending"):
            return redirect(url_for("schedule.confirm_start_date", project_id=project.id))
        reviewed_key = request.form.get("reviewed_start", "")
        try:
            if reviewed_key != SD.review_key(pending, copied):
                raise SD.StartDateChanged()
            message = SD.send_start_date_to_client(project.id, organization.id, reviewed_key=reviewed_key)
        except SD.StartDateChanged:
            flash("The start date or recipients changed. Nothing was sent. Review the details below.", "error")
            return redirect(url_for("schedule.confirm_start_date", project_id=project.id))
        status = (getattr(message, "status", "") or "").upper()
        if status == SD.STATUS_LOCAL_CAPTURED:
            flash("Start date saved for testing. No email was sent to the client.", "success")
            return redirect(url_for("schedule.planning", project_id=project.id))
        if status == SD.STATUS_ACCEPTED:
            also = f" Also copied: {', '.join(copied)}." if copied else ""
            flash(f"Start date emailed to {pending['client_name'] or pending['email']} ({pending['email']}).{also}", "success")
            return redirect(url_for("schedule.planning", project_id=project.id))
        if message is None:
            flash("Another update was recorded. Check the current start date and email status.", "error")
        return redirect(url_for("schedule.confirm_start_date", project_id=project.id))
    from app.services.change_order_review import _organization_name

    return render_template("schedule/confirm_start_date.html", project=project, pending=pending, copied=copied,
                           reviewed_start=SD.review_key(pending, copied) if pending else None,
                           company_name=_organization_name(organization.id))


# ---------------------------------------------------------------------------------------------- governed planning
@schedule_bp.route("/projects/<int:project_id>/planning", methods=["GET", "POST"])
def planning(project_id):
    """Governed scheduling (Joel, 30 Oct 2026): anticipated start, preliminary schedule, Gantt, window
    confirmation, Company Schedule Change Requests, delivery-change drafts and procurement windows."""
    from app.models import Project, WorkScheduleItem
    from app.models.schedule_governance import CompanyScheduleChangeRequest, ScheduleExternalDraft
    from app.services import governed_schedule as GS

    organization = _org()
    project = Project.query.filter_by(id=project_id, organization_id=organization.id).first_or_404()
    crew_size = request.args.get("crew_size", default=GS.DEFAULT_CREW_SIZE, type=int)
    if not 1 <= crew_size <= 20:
        flash("Choose a crew size from 1 to 20.", "error")
        crew_size = GS.DEFAULT_CREW_SIZE
    here = url_for("schedule.planning", project_id=project.id, crew_size=crew_size)
    actor = (getattr(current_user, "display_name", None) or getattr(current_user, "email", "") or "").strip()
    if request.method == "POST":
        action = request.form.get("action", "")
        form = request.form
        try:
            if action == "anticipated_start":
                GS.set_anticipated_start(project, form.get("anticipated_start", ""), actor=actor)
                flash("Anticipated construction start saved. It is a planning input only.", "success")
            elif action == "apply_preliminary":
                created = GS.apply_preliminary_schedule(
                    project, crew_size=form.get("crew_size", type=int) or 0, reviewed_key=form.get("reviewed_key", "")
                )
                flash(f"{len(created)} anticipated window{'s' if len(created) != 1 else ''} added. Confirm each "
                      "window when it is firm.", "success")
            elif action == "confirm_window":
                item = WorkScheduleItem.query.filter_by(id=form.get("item_id", type=int), project_id=project.id,
                                                        organization_id=organization.id).first_or_404()
                GS.confirm_window(item, actor=actor, reviewed_dates=(
                    form.get("reviewed_start"), form.get("reviewed_end"),
                ))
                flash("Window confirmed.", "success")
            elif action in ("approve_project", "approve_company", "reject", "override"):
                change = CompanyScheduleChangeRequest.query.filter_by(
                    id=form.get("request_id", type=int), project_id=project.id,
                    organization_id=organization.id).first_or_404()
                if action == "approve_project":
                    GS.approve_change(change, user=current_user, authority="project", note=form.get("note", ""))
                elif action == "approve_company":
                    GS.approve_change(change, user=current_user, authority="company", note=form.get("note", ""))
                elif action == "reject":
                    GS.reject_change(change, user=current_user, note=form.get("note", ""))
                else:
                    GS.owner_override(change, user=current_user, reason=form.get("note", ""))
                flash(f"Change request #{change.id}: {change.status.lower()}.", "success")
                _flash_delivery_proposals()
            elif action in ("send_draft", "discard_draft"):
                draft = ScheduleExternalDraft.query.filter_by(id=form.get("draft_id", type=int), project_id=project.id,
                                                              organization_id=organization.id).first_or_404()
                if action == "send_draft":
                    sent = GS.send_draft(draft, user=current_user)
                    flash(f"Sent to the supplier: {len(sent)} delivery change{'s' if len(sent) != 1 else ''}. "
                          "The agreed delivery stands until they answer.", "success")
                else:
                    GS.discard_draft(draft, user=current_user)
                    flash("Draft discarded. Nothing was sent.", "success")
            else:
                abort(400)
        except (GS.GovernedScheduleError, ScheduleError, ScheduleNotFoundError) as exc:
            from app import db

            db.session.rollback()
            flash(str(exc), "error")
        return redirect(here)
    preliminary, preliminary_error = [], None
    if project.anticipated_start is not None:
        try:
            preliminary = GS.preliminary_schedule(project, crew_size=crew_size)
        except GS.GovernedScheduleError as exc:
            preliminary_error = str(exc)
    return render_template("schedule/planning.html", project=project, preliminary=preliminary,
                           crew_size=crew_size, reviewed_key=GS.preliminary_key(preliminary, crew_size),
                           preliminary_error=preliminary_error, gantt=GS.gantt(project),
                           requests=GS.open_requests(project), drafts=GS.pending_drafts(project),
                           procurement=GS.procurement_plan(project, today=local_today()))
