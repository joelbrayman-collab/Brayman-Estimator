"""FG-035 CORE CLOSE — CLOSED-Project assertion and Close/Reopen transitions.

Slice B owns the shared fail-closed helper for NEW operational work.
Option A owns Close Project / Reopen Project. Authorization is Instance
Owner or future System Administrator — not Domain B.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import update

from app import db
from app.models.project import (
    OPERATING_EVENT_CLOSE,
    OPERATING_EVENT_REOPEN,
    OPERATING_STATE_ACTIVE,
    OPERATING_STATE_CLOSED,
    Project,
    ProjectOperatingStateEvent,
)
from app.models.user import User
from app.presentation.contractor_copy import (
    PROJECT_ALREADY_CLOSED,
    PROJECT_ALREADY_CURRENT,
    PROJECT_CLOSE_OPEN_PUNCH_REQUIRED,
    PROJECT_CLOSED_NEW_WORK,
    PROJECT_LIST_CLOSED,
    PROJECT_LIST_CURRENT,
)
from app.services.instance_authority import (
    is_instance_owner,
    is_system_administrator,
)
from app.services.organization_records import require_organization_project


class ProjectClosedError(Exception):
    """Raised when NEW operational work is attempted on a CLOSED Project."""

    def __init__(self, message: str = PROJECT_CLOSED_NEW_WORK):
        super().__init__(message)


class ProjectLifecycleError(Exception):
    """Contractor-facing Close / Reopen failure. No lifecycle mutation."""


class ProjectLifecycleUnauthorizedError(ProjectLifecycleError):
    """Caller is not the effective Instance Owner or System Administrator."""


def project_is_closed(project) -> bool:
    return (
        project is not None
        and getattr(project, "operating_state", None) == OPERATING_STATE_CLOSED
    )


def project_is_current_operating(project) -> bool:
    return (
        project is not None
        and getattr(project, "operating_state", None) == OPERATING_STATE_ACTIVE
    )


def _begin_immediate_sqlite():
    """Take a SQLite RESERVED lock before Close and operational writers contend."""
    bind = db.session.get_bind()
    if bind is None or bind.dialect.name != "sqlite":
        return
    try:
        db.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    except Exception:
        # SQLAlchemy already opened a deferred transaction; the predicate UPDATE
        # is the first DML and upgrades the lock.
        return


def claim_active_project_for_write(project, error_cls=ProjectClosedError):
    """Same-transaction predicate: the Project is still ACTIVE.

    UPDATE ... WHERE operating_state='ACTIVE' contends with Close. A Python
    read of project.operating_state is not sufficient (P7-03 / P6-07).
    """
    pk = getattr(project, "id", None)
    if pk is None:
        raise error_cls(PROJECT_CLOSED_NEW_WORK)
    _begin_immediate_sqlite()
    result = db.session.execute(
        update(Project)
        .where(
            Project.id == int(pk),
            Project.operating_state == OPERATING_STATE_ACTIVE,
        )
        .values(operating_state=OPERATING_STATE_ACTIVE)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.session.rollback()
        raise error_cls(PROJECT_CLOSED_NEW_WORK)
    try:
        db.session.expire(project, ["operating_state"])
    except Exception:
        pass


def raise_if_project_closed(project, error_cls=ProjectClosedError):
    """Fail closed for NEW operational work on a CLOSED Project.

    Claims ACTIVE in the current transaction so a concurrent Close cannot
    commit first while this write still proceeds.
    """
    claim_active_project_for_write(project, error_cls)


def actor_can_close_or_reopen(user, organization_id: str) -> bool:
    return is_instance_owner(user, organization_id) or is_system_administrator(
        user, organization_id
    )


def hub_operating_template_vars(project, organization_id, user) -> dict:
    closed = project_is_closed(project)
    return {
        "project_is_closed": closed,
        "can_manage_operating_lifecycle": actor_can_close_or_reopen(
            user, organization_id
        ),
        "operating_identity": (
            PROJECT_LIST_CLOSED if closed else PROJECT_LIST_CURRENT
        ),
    }


def _load_actor(actor) -> User:
    if isinstance(actor, User):
        loaded = actor
    else:
        loaded = db.session.get(User, actor)
    if loaded is None:
        raise ProjectLifecycleUnauthorizedError(
            "You are not allowed to change this Project's operating state."
        )
    return loaded


def _require_lifecycle_authority(actor, organization_id: str) -> User:
    loaded = _load_actor(actor)
    if not actor_can_close_or_reopen(loaded, organization_id):
        raise ProjectLifecycleUnauthorizedError(
            "You are not allowed to change this Project's operating state."
        )
    return loaded


def _actor_identifier(user: User) -> str:
    name = (user.display_name or "").strip()
    if name:
        return name[:150]
    return f"user-{user.id}"[:150]


OVER_BILLED_PREFIX = "This job has been invoiced"


def over_billed_message(over) -> str:
    return (f"{OVER_BILLED_PREFIX} ${over:,.2f} (before HST) more than its contract after the approved credits. Nothing was closed. "
            "Void and remake the invoice (reverse any payment on it first), or confirm that you want to close the job as it stands.")


def _explicit_open_punch_confirmation(value) -> bool:
    if value is True:
        return True
    if value is False or value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


STALE_CLOSE = ("The open punch items or the invoiced amount changed after you opened this page, so the job was not closed. "
               "Check them again below and confirm on purpose.")


STALE_LIFECYCLE = ("This job was closed or reopened by someone else after you opened this page, so nothing was changed. "
                   "Reload the page, see where the job stands now, and decide again.")


def lifecycle_cycle(project_id) -> str:
    """The newest close or reopen of the job: a close or reopen page is bound to the state it was served in, so an old page can never
    undo a later close or reopen."""
    row = (ProjectOperatingStateEvent.query.filter_by(project_id=project_id)
           .order_by(ProjectOperatingStateEvent.id.desc()).with_entities(ProjectOperatingStateEvent.id).first())
    return str(row[0] if row else 0)


def _refuse_old_lifecycle_page(loaded, seen_cycle):
    if seen_cycle is not None and str(seen_cycle) != lifecycle_cycle(loaded.id):
        db.session.rollback()
        raise ProjectLifecycleError(STALE_LIFECYCLE)


def close_basis(project, *, organization_id=None) -> str:
    """What the close page showed and asked to be confirmed: the open punch items (and what each says) and how far the job is over-billed."""
    import hashlib

    from app.services.accounting import billed_over_contract
    from app.services.project_punch_list import open_punch_basis

    org_id = organization_id or project.organization_id
    over = billed_over_contract(org_id, project.id)
    return hashlib.sha256(f"{open_punch_basis(project, organization_id=org_id)}|{over}".encode()).hexdigest()[:24]


def close_project(
    project,
    actor,
    *,
    organization_id=None,
    confirm_open_punch=False,
    confirm_over_billed=False,
    seen_basis=None,
    seen_cycle=None,
):
    """ACTIVE → CLOSED. Appends exactly one CLOSE event. Not idempotent.

    Unused OPEN public invitations are REVOKED in this same transaction.
    Open Punch does not hard-block; it requires explicit confirmation.
    """
    from app.services.project_final_walkthrough import _revoke_open_invitations
    from app.services.project_punch_list import project_has_open_punch_list_items

    loaded = require_organization_project(
        project,
        organization_id=organization_id,
        error_class=ProjectLifecycleError,
        message="Project not found.",
    )
    org_id = loaded.organization_id
    user = _require_lifecycle_authority(actor, org_id)
    _begin_immediate_sqlite()
    db.session.expire_all()
    _refuse_old_lifecycle_page(loaded, seen_cycle)
    if seen_basis is not None and str(seen_basis) != close_basis(loaded, organization_id=org_id):
        db.session.rollback()
        raise ProjectLifecycleError(STALE_CLOSE)
    if project_has_open_punch_list_items(
        loaded, organization_id=org_id
    ) and not _explicit_open_punch_confirmation(confirm_open_punch):
        db.session.rollback()
        raise ProjectLifecycleError(PROJECT_CLOSE_OPEN_PUNCH_REQUIRED)
    from app.services.accounting import billed_over_contract

    over = billed_over_contract(org_id, loaded.id)
    if over > 0 and not _explicit_open_punch_confirmation(confirm_over_billed):
        db.session.rollback()
        raise ProjectLifecycleError(over_billed_message(over))
    now = datetime.utcnow()
    result = db.session.execute(
        update(Project)
        .where(
            Project.id == loaded.id,
            Project.operating_state == OPERATING_STATE_ACTIVE,
        )
        .values(
            operating_state=OPERATING_STATE_CLOSED,
            operating_state_changed_at=now,
            operating_state_changed_by_user_id=user.id,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.session.rollback()
        raise ProjectLifecycleError(PROJECT_ALREADY_CLOSED)
    db.session.add(
        ProjectOperatingStateEvent(
            organization_id=org_id,
            project_id=loaded.id,
            event=OPERATING_EVENT_CLOSE,
            previous_state=OPERATING_STATE_ACTIVE,
            new_state=OPERATING_STATE_CLOSED,
            actor_user_id=user.id,
            actor_identifier=_actor_identifier(user),
            created_at=now,
        )
    )
    from app.services.project_stage import STAGE_COMPLETED, advance_project_stage

    advance_project_stage(loaded, STAGE_COMPLETED, event="project closed")
    try:
        _revoke_open_invitations(loaded, now=now)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    db.session.refresh(loaded)
    from app.services.accounting_project_sync import project_changed

    project_changed(loaded, actor=actor if hasattr(actor, "id") else None)  # inactive in QuickBooks, never deleted
    return loaded


def reopen_project(project, actor, *, organization_id=None, seen_cycle=None):
    """CLOSED → ACTIVE. Appends exactly one REOPEN event. Not idempotent."""
    loaded = require_organization_project(
        project,
        organization_id=organization_id,
        error_class=ProjectLifecycleError,
        message="Project not found.",
    )
    org_id = loaded.organization_id
    user = _require_lifecycle_authority(actor, org_id)
    _begin_immediate_sqlite()
    db.session.expire_all()
    _refuse_old_lifecycle_page(loaded, seen_cycle)
    now = datetime.utcnow()
    result = db.session.execute(
        update(Project)
        .where(
            Project.id == loaded.id,
            Project.operating_state == OPERATING_STATE_CLOSED,
        )
        .values(
            operating_state=OPERATING_STATE_ACTIVE,
            operating_state_changed_at=now,
            operating_state_changed_by_user_id=user.id,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.session.rollback()
        raise ProjectLifecycleError(PROJECT_ALREADY_CURRENT)
    db.session.add(
        ProjectOperatingStateEvent(
            organization_id=org_id,
            project_id=loaded.id,
            event=OPERATING_EVENT_REOPEN,
            previous_state=OPERATING_STATE_CLOSED,
            new_state=OPERATING_STATE_ACTIVE,
            actor_user_id=user.id,
            actor_identifier=_actor_identifier(user),
            created_at=now,
        )
    )
    from app.services.project_stage import reopen_project_stage

    reopen_project_stage(loaded)
    db.session.commit()
    db.session.refresh(loaded)
    from app.services.accounting_project_sync import project_changed

    project_changed(loaded, actor=actor if hasattr(actor, "id") else None)  # active again in QuickBooks
    return loaded
