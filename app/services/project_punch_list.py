"""FG-035 CORE CLOSE C1 — Contractor Punch List.

Authoritative physical-work Punch List. C1 creates CONTRACTOR origin only.
Client Final Walkthrough / Completion Sign-Off are not implemented here.
"""

from __future__ import annotations

from datetime import datetime

from app import db
from app.models.punch_list import (
    PUNCH_LIST_EVENT_COMPLETED,
    PUNCH_LIST_EVENT_CREATED,
    PUNCH_LIST_EVENT_REOPENED,
    PUNCH_LIST_EVENT_UPDATED,
    PUNCH_LIST_ORIGIN_CLIENT_WALKTHROUGH,
    PUNCH_LIST_ORIGIN_CONTRACTOR,
    PUNCH_LIST_SOURCE_CHANGE_ORDER,
    PUNCH_LIST_SOURCE_ORIGINAL_SCOPE,
    PUNCH_LIST_SOURCE_OTHER,
    PUNCH_LIST_STATUS_COMPLETE,
    PUNCH_LIST_STATUS_OPEN,
    PUNCH_LIST_WORK_SOURCES,
    ProjectPunchListItem,
    ProjectPunchListItemEvent,
)
from app.models.project import Project
from app.models.user import User
from app.models.work_structure import (
    SCOPE_ORIGINAL,
    WORK_STATUS_ACTIVE,
    ProjectWorkElement,
)
from app.presentation.contractor_copy import (
    PUNCH_LIST_CHANGE_ORDER,
    PUNCH_LIST_CHANGE_ORDER_REQUIRED,
    PUNCH_LIST_COMPLETE_EDIT,
    PUNCH_LIST_DESCRIPTION_REQUIRED,
    PUNCH_LIST_INVALID_ASSOCIATION,
    PUNCH_LIST_INVALID_SOURCE,
    PUNCH_LIST_ITEM_NOT_FOUND,
    PUNCH_LIST_OPEN_ITEMS_BLOCK_SIGN_OFF,
    PUNCH_LIST_ORIGINAL_SCOPE,
    PUNCH_LIST_OTHER,
    PUNCH_LIST_STATUS_COMPLETE_LABEL,
    PUNCH_LIST_STATUS_OPEN_LABEL,
    PUNCH_LIST_SUMMARY_COMPLETE,
    PUNCH_LIST_SUMMARY_EMPTY,
    PROJECT_CLOSED_NEW_WORK,
)
from app.project_controls.models import ChangeOrder
from app.services.project_operating_lifecycle import (
    project_is_closed,
    raise_if_project_closed,
)
from app.services.organization_records import require_organization_project


class PunchListError(Exception):
    """Contractor-facing Punch List failure. No Punch List mutation."""


class PunchListNotFoundError(PunchListError):
    """Org-scoped Punch List item was not found."""


class PunchListIncompleteError(PunchListError):
    """OPEN Punch List items remain. Future Completion Sign-Off seam."""


def _load_actor(actor) -> User:
    if isinstance(actor, User):
        loaded = actor
    else:
        loaded = db.session.get(User, actor)
    if loaded is None:
        raise PunchListError("You are not allowed to change this Punch List.")
    return loaded


def _actor_identifier(user: User) -> str:
    name = (user.display_name or "").strip()
    if name:
        return name[:150]
    return f"user-{user.id}"[:150]


def _require_project(project, organization_id=None) -> Project:
    return require_organization_project(
        project,
        organization_id=organization_id,
        error_class=PunchListNotFoundError,
        message="Project not found.",
    )


def _optional_int(value):
    if value is None or value == "":
        return None
    text = str(value)
    # Plain ASCII digits only: int() would also take "1_0", " 7 ", Unicode digits and 40-digit numbers
    # (which overflow the database column and crash the request).
    if not (text.isascii() and text.isdigit() and len(text) <= 12):
        raise PunchListError("Choose a valid work association.")
    return int(text)


def _replayed_item(loaded, user, text, source_type, work_id, co_id, origin, after_item_id):
    """The same form posted again. The form carries the newest item id it was drawn with; an item the same person
    already made from identical content AFTER that id is this submission's own result, so it is returned and nothing
    new is made. A form drawn later (a deliberate second entry) carries a higher id and adds a second item. With no id
    on the post there is no identity to replay, so nothing is treated as a replay."""
    try:
        after = _optional_int(after_item_id)
    except PunchListError:
        raise PunchListError("This form is out of date. Reload the page and try again.")
    if after is None:
        return None
    return (
        ProjectPunchListItem.query.filter(
            ProjectPunchListItem.organization_id == loaded.organization_id,
            ProjectPunchListItem.project_id == loaded.id,
            ProjectPunchListItem.id > after,
            ProjectPunchListItem.description == text,
            ProjectPunchListItem.work_source_type == source_type,
            ProjectPunchListItem.source_project_work_id == work_id,
            ProjectPunchListItem.source_change_order_id == co_id,
            ProjectPunchListItem.origin_type == origin,
            ProjectPunchListItem.created_by_user_id == user.id,
        )
        .order_by(ProjectPunchListItem.id.asc())
        .first()
    )


def _append_event(item, *, event, actor, previous_status, new_status):
    db.session.add(
        ProjectPunchListItemEvent(
            organization_id=item.organization_id,
            project_id=item.project_id,
            punch_list_item_id=item.id,
            event=event,
            previous_status=previous_status,
            new_status=new_status,
            actor_user_id=actor.id,
            actor_identifier=_actor_identifier(actor),
        )
    )


def _resolve_sources(
    project: Project,
    work_source_type,
    source_project_work_id,
    source_change_order_id,
):
    source_type = (work_source_type or "").strip()
    if source_type not in PUNCH_LIST_WORK_SOURCES:
        raise PunchListError(PUNCH_LIST_INVALID_SOURCE)
    work_id = _optional_int(source_project_work_id)
    co_id = _optional_int(source_change_order_id)
    if source_type == PUNCH_LIST_SOURCE_ORIGINAL_SCOPE:
        if co_id is not None:
            raise PunchListError(PUNCH_LIST_INVALID_ASSOCIATION)
        if work_id is None:
            return source_type, None, None
        element = ProjectWorkElement.query.filter_by(
            id=work_id,
            project_id=project.id,
            organization_id=project.organization_id,
        ).first()
        if (
            element is None
            or element.scope_origin != SCOPE_ORIGINAL
            or element.status != WORK_STATUS_ACTIVE
        ):
            raise PunchListError(PUNCH_LIST_INVALID_ASSOCIATION)
        return source_type, element.id, None
    if source_type == PUNCH_LIST_SOURCE_CHANGE_ORDER:
        if work_id is not None:
            raise PunchListError(PUNCH_LIST_INVALID_ASSOCIATION)
        if co_id is None:
            raise PunchListError(PUNCH_LIST_CHANGE_ORDER_REQUIRED)
        change_order = ChangeOrder.query.filter_by(id=co_id).first()
        if change_order is None or change_order.project_id != project.id:
            raise PunchListError(PUNCH_LIST_INVALID_ASSOCIATION)
        if change_order.project.organization_id != project.organization_id:
            raise PunchListError(PUNCH_LIST_INVALID_ASSOCIATION)
        return source_type, None, change_order.id
    if work_id is not None or co_id is not None:
        raise PunchListError(PUNCH_LIST_INVALID_ASSOCIATION)
    return source_type, None, None


STALE_PUNCH_ITEM = ("This item was changed after you opened this page, so nothing was saved. "
                    "Reload the page, check what it says now, and make your change again on purpose.")


def punch_revision(item) -> str:
    """What a punch-list item said when a page showed it: its words, where the work came from, and whether it is open."""
    import hashlib

    text = "|".join(str(x) for x in (item.id, item.status, item.description, item.work_source_type,
                                     item.source_project_work_id, item.source_change_order_id, len(item.events or [])))
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def _check_punch_revision(item, seen) -> None:
    if seen is not None and str(seen) != punch_revision(item):
        db.session.rollback()
        raise PunchListError(STALE_PUNCH_ITEM)


def open_punch_basis(project, *, organization_id=None) -> str:
    """The open items a page of the project showed, with what each said. A close that acknowledged these must still be looking at them."""
    import hashlib

    items = list_open_punch_list_items(project, organization_id=organization_id)
    return hashlib.sha256("|".join(f"{i.id}:{punch_revision(i)}" for i in items).encode()).hexdigest()[:24]


def list_punch_list_items(project, *, organization_id=None):
    loaded = _require_project(project, organization_id)
    return (
        ProjectPunchListItem.query.filter_by(
            organization_id=loaded.organization_id,
            project_id=loaded.id,
        )
        .order_by(ProjectPunchListItem.id.asc())
        .all()
    )


def list_open_punch_list_items(project, *, organization_id=None):
    loaded = _require_project(project, organization_id)
    return (
        ProjectPunchListItem.query.filter_by(
            organization_id=loaded.organization_id,
            project_id=loaded.id,
            status=PUNCH_LIST_STATUS_OPEN,
        )
        .order_by(ProjectPunchListItem.id.asc())
        .all()
    )


def get_punch_list_item(project, item_id, *, organization_id=None):
    loaded = _require_project(project, organization_id)
    item = ProjectPunchListItem.query.filter_by(
        id=item_id,
        organization_id=loaded.organization_id,
        project_id=loaded.id,
    ).first()
    if item is None:
        raise PunchListNotFoundError(PUNCH_LIST_ITEM_NOT_FOUND)
    return item


def project_has_open_punch_list_items(project, *, organization_id=None) -> bool:
    return len(list_open_punch_list_items(project, organization_id=organization_id)) > 0


def is_punch_list_complete(project, *, organization_id=None) -> bool:
    return not project_has_open_punch_list_items(
        project, organization_id=organization_id
    )


def require_punch_list_complete(project, *, organization_id=None):
    """Future Completion Sign-Off hard-gate seam. No Sign-Off product here."""
    if project_has_open_punch_list_items(project, organization_id=organization_id):
        raise PunchListIncompleteError(PUNCH_LIST_OPEN_ITEMS_BLOCK_SIGN_OFF)


def punch_list_summary_copy(project, *, organization_id=None) -> str:
    items = list_punch_list_items(project, organization_id=organization_id)
    if not items:
        return PUNCH_LIST_SUMMARY_EMPTY
    open_count = sum(1 for item in items if item.status == PUNCH_LIST_STATUS_OPEN)
    complete_count = len(items) - open_count
    if open_count == 0:
        return PUNCH_LIST_SUMMARY_COMPLETE
    return f"{open_count} open · {complete_count} complete"


def punch_list_work_source_label(item: ProjectPunchListItem) -> str:
    if item.work_source_type == PUNCH_LIST_SOURCE_ORIGINAL_SCOPE:
        if item.source_project_work is not None:
            return f"{PUNCH_LIST_ORIGINAL_SCOPE} · {item.source_project_work.display_name}"
        return PUNCH_LIST_ORIGINAL_SCOPE
    if item.work_source_type == PUNCH_LIST_SOURCE_CHANGE_ORDER:
        change_order = item.source_change_order
        if change_order is not None:
            return f"{PUNCH_LIST_CHANGE_ORDER} · {change_order.number}"
        return PUNCH_LIST_CHANGE_ORDER
    return PUNCH_LIST_OTHER


def punch_list_status_label(status: str) -> str:
    if status == PUNCH_LIST_STATUS_COMPLETE:
        return PUNCH_LIST_STATUS_COMPLETE_LABEL
    return PUNCH_LIST_STATUS_OPEN_LABEL


def punch_list_origin_label(origin_type: str) -> str:
    if origin_type == PUNCH_LIST_ORIGIN_CLIENT_WALKTHROUGH:
        return "Client Walkthrough"
    return "Contractor"


def list_original_scope_choices(project, *, organization_id=None):
    loaded = _require_project(project, organization_id)
    return (
        ProjectWorkElement.query.filter_by(
            organization_id=loaded.organization_id,
            project_id=loaded.id,
            scope_origin=SCOPE_ORIGINAL,
            status=WORK_STATUS_ACTIVE,
        )
        .order_by(ProjectWorkElement.sort_order.asc(), ProjectWorkElement.id.asc())
        .all()
    )


def list_change_order_choices(project, *, organization_id=None):
    loaded = _require_project(project, organization_id)
    return (
        ChangeOrder.query.filter_by(project_id=loaded.id)
        .order_by(ChangeOrder.id.asc())
        .all()
    )


def hub_punch_list_template_vars(project, organization_id, user) -> dict:
    items = list_punch_list_items(project, organization_id=organization_id)
    open_count = sum(1 for item in items if item.status == PUNCH_LIST_STATUS_OPEN)
    complete_count = len(items) - open_count
    return {
        "punch_list_items": items,
        "punch_list_open_count": open_count,
        "punch_list_complete_count": complete_count,
        "punch_list_is_complete": open_count == 0,
        "punch_list_summary": punch_list_summary_copy(
            project, organization_id=organization_id
        ),
        "punch_list_can_mutate": not project_is_closed(project),
        # The form carries the newest item id it was drawn with. A second post of the same form (a double click)
        # finds its own item already after that id; a deliberate second entry is drawn from a fresh page and is not.
        "punch_list_last_item_id": max([item.id for item in items], default=0),
        "punch_list_original_work": list_original_scope_choices(
            project, organization_id=organization_id
        ),
        "punch_list_change_orders": list_change_order_choices(
            project, organization_id=organization_id
        ),
        "punch_revision": punch_revision,
        "punch_list_work_source_label": punch_list_work_source_label,
        "punch_list_status_label": punch_list_status_label,
        "punch_list_origin_label": punch_list_origin_label,
    }


def create_punch_list_item(
    project,
    actor,
    *,
    description,
    work_source_type,
    source_project_work_id=None,
    source_change_order_id=None,
    organization_id=None,
    after_item_id=None,
):
    loaded = _require_project(project, organization_id)
    raise_if_project_closed(loaded, PunchListError)
    user = _load_actor(actor)
    text = (description or "").strip()
    if not text:
        raise PunchListError(PUNCH_LIST_DESCRIPTION_REQUIRED)
    source_type, work_id, co_id = _resolve_sources(
        loaded,
        work_source_type,
        source_project_work_id,
        source_change_order_id,
    )
    again = _replayed_item(
        loaded, user, text, source_type, work_id, co_id, PUNCH_LIST_ORIGIN_CONTRACTOR, after_item_id
    )
    if again is not None:
        db.session.rollback()
        return again
    now = datetime.utcnow()
    item = ProjectPunchListItem(
        organization_id=loaded.organization_id,
        project_id=loaded.id,
        description=text,
        status=PUNCH_LIST_STATUS_OPEN,
        work_source_type=source_type,
        source_project_work_id=work_id,
        source_change_order_id=co_id,
        origin_type=PUNCH_LIST_ORIGIN_CONTRACTOR,
        created_by_user_id=user.id,
        created_at=now,
        updated_at=now,
    )
    db.session.add(item)
    db.session.flush()
    _append_event(
        item,
        event=PUNCH_LIST_EVENT_CREATED,
        actor=user,
        previous_status=None,
        new_status=PUNCH_LIST_STATUS_OPEN,
    )
    db.session.commit()
    return item


def create_punch_list_item_from_client_walkthrough(
    project,
    actor,
    *,
    description,
    work_source_type,
    source_project_work_id=None,
    source_change_order_id=None,
    organization_id=None,
    commit=True,
):
    """C2 accept-to-Punch-List. Origin is CLIENT_WALKTHROUGH. C1 create stays CONTRACTOR.

    Walkthrough Accept owns the transaction (R03A). Pass commit=False so Punch
    create/event participate in the caller commit. Standalone C1 create still
    commits itself.
    """
    loaded = _require_project(project, organization_id)
    raise_if_project_closed(loaded, PunchListError)
    user = _load_actor(actor)
    text = (description or "").strip()
    if not text:
        raise PunchListError(PUNCH_LIST_DESCRIPTION_REQUIRED)
    source_type, work_id, co_id = _resolve_sources(
        loaded,
        work_source_type,
        source_project_work_id,
        source_change_order_id,
    )
    now = datetime.utcnow()
    item = ProjectPunchListItem(
        organization_id=loaded.organization_id,
        project_id=loaded.id,
        description=text,
        status=PUNCH_LIST_STATUS_OPEN,
        work_source_type=source_type,
        source_project_work_id=work_id,
        source_change_order_id=co_id,
        origin_type=PUNCH_LIST_ORIGIN_CLIENT_WALKTHROUGH,
        created_by_user_id=user.id,
        created_at=now,
        updated_at=now,
    )
    db.session.add(item)
    db.session.flush()
    _append_event(
        item,
        event=PUNCH_LIST_EVENT_CREATED,
        actor=user,
        previous_status=None,
        new_status=PUNCH_LIST_STATUS_OPEN,
    )
    if commit:
        db.session.commit()
    return item


def update_punch_list_item(
    project,
    item_id,
    actor,
    *,
    description,
    work_source_type,
    source_project_work_id=None,
    source_change_order_id=None,
    organization_id=None,
    seen_revision=None,
):
    loaded = _require_project(project, organization_id)
    raise_if_project_closed(loaded, PunchListError)
    user = _load_actor(actor)
    from app.services.company_claim import claim_company

    claim_company(loaded.organization_id)   # one writer at a time; what is read next is what the other writer saved
    item = get_punch_list_item(loaded, item_id, organization_id=loaded.organization_id)
    db.session.refresh(item)
    if item.status != PUNCH_LIST_STATUS_OPEN:
        raise PunchListError(PUNCH_LIST_COMPLETE_EDIT)
    text = (description or "").strip()
    if not text:
        raise PunchListError(PUNCH_LIST_DESCRIPTION_REQUIRED)
    source_type, work_id, co_id = _resolve_sources(
        loaded,
        work_source_type,
        source_project_work_id,
        source_change_order_id,
    )
    if (
        item.description == text
        and item.work_source_type == source_type
        and item.source_project_work_id == work_id
        and item.source_change_order_id == co_id
    ):
        db.session.rollback()
        return item  # the same edit pressed twice: nothing changes, no second history line
    _check_punch_revision(item, seen_revision)
    item.description = text
    item.work_source_type = source_type
    item.source_project_work_id = work_id
    item.source_change_order_id = co_id
    item.updated_at = datetime.utcnow()
    _append_event(
        item,
        event=PUNCH_LIST_EVENT_UPDATED,
        actor=user,
        previous_status=PUNCH_LIST_STATUS_OPEN,
        new_status=PUNCH_LIST_STATUS_OPEN,
    )
    db.session.commit()
    return item


def complete_punch_list_item(project, item_id, actor, *, organization_id=None, seen_revision=None):
    loaded = _require_project(project, organization_id)
    raise_if_project_closed(loaded, PunchListError)
    user = _load_actor(actor)
    from app.services.company_claim import claim_company

    claim_company(loaded.organization_id)   # one writer at a time; what is read next is what the other writer saved
    item = get_punch_list_item(loaded, item_id, organization_id=loaded.organization_id)
    db.session.refresh(item)
    if item.status != PUNCH_LIST_STATUS_OPEN:
        db.session.rollback()
        return item  # already complete (a double press or a second tab): same result, no second event
    _check_punch_revision(item, seen_revision)
    previous = item.status
    now = datetime.utcnow()
    item.status = PUNCH_LIST_STATUS_COMPLETE
    item.completed_at = now
    item.completed_by_user_id = user.id
    item.updated_at = now
    _append_event(
        item,
        event=PUNCH_LIST_EVENT_COMPLETED,
        actor=user,
        previous_status=previous,
        new_status=PUNCH_LIST_STATUS_COMPLETE,
    )
    db.session.commit()
    return item


def reopen_punch_list_item(project, item_id, actor, *, organization_id=None, seen_revision=None):
    loaded = _require_project(project, organization_id)
    raise_if_project_closed(loaded, PunchListError)
    user = _load_actor(actor)
    from app.services.company_claim import claim_company

    claim_company(loaded.organization_id)   # one writer at a time; what is read next is what the other writer saved
    item = get_punch_list_item(loaded, item_id, organization_id=loaded.organization_id)
    db.session.refresh(item)
    if item.status != PUNCH_LIST_STATUS_COMPLETE:
        db.session.rollback()
        return item  # already open: same result, no second event
    _check_punch_revision(item, seen_revision)
    previous = item.status
    now = datetime.utcnow()
    item.status = PUNCH_LIST_STATUS_OPEN
    item.completed_at = None
    item.completed_by_user_id = None
    item.updated_at = now
    _append_event(
        item,
        event=PUNCH_LIST_EVENT_REOPENED,
        actor=user,
        previous_status=previous,
        new_status=PUNCH_LIST_STATUS_OPEN,
    )
    db.session.commit()
    return item
