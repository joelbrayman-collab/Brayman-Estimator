"""FG-035 SCH-B optional Organization Crew configuration.

Period membership is only enough to answer who was on a named crew during
a scheduled window. This is not HR and not FG-008 Crew Template.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy.exc import IntegrityError

from app import db
from app.services.company_claim import claim_company
from app.services.local_time import local_today
from app.models.organization_crew import (
    CREW_STATUS_ACTIVE,
    CREW_STATUS_INACTIVE,
    OrganizationCrew,
    OrganizationCrewMember,
)
from app.models.user import User, UserMembership
from app.services.organizations import get_current_organization_id


class CrewError(Exception):
    """Raised when a Crew mutation cannot complete."""


class CrewNotFoundError(CrewError):
    """Raised when a Crew row is missing or cross-org."""


def _org_id(organization_id: Optional[str] = None) -> str:
    return organization_id or get_current_organization_id()


def parse_crew_date(value) -> date:
    if value is None or str(value).strip() == "":
        raise CrewError("Choose a date.")
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise CrewError("Enter a valid date.") from exc


def require_active_org_user(user_id: int, organization_id: str) -> User:
    user = db.session.get(User, user_id)
    if user is None or not user.is_active:
        raise CrewNotFoundError("That person was not found.")
    membership = UserMembership.query.filter_by(
        user_id=user.id,
        organization_id=organization_id,
        is_active=True,
    ).first()
    if membership is None:
        raise CrewError("That person does not belong to this organization.")
    return user


def list_org_people(organization_id: Optional[str] = None) -> list[User]:
    org_id = _org_id(organization_id)
    return (
        User.query.join(UserMembership, UserMembership.user_id == User.id)
        .filter(
            UserMembership.organization_id == org_id,
            UserMembership.is_active.is_(True),
            User.is_active.is_(True),
        )
        .order_by(User.display_name, User.id)
        .all()
    )


def get_crew(crew_id: int, *, organization_id: Optional[str] = None) -> OrganizationCrew:
    org_id = _org_id(organization_id)
    crew = OrganizationCrew.query.filter_by(id=crew_id, organization_id=org_id).first()
    if crew is None:
        raise CrewNotFoundError("Crew not found.")
    return crew


def list_crews(organization_id: Optional[str] = None, *, include_inactive: bool = False):
    org_id = _org_id(organization_id)
    query = OrganizationCrew.query.filter_by(organization_id=org_id)
    if not include_inactive:
        query = query.filter_by(status=CREW_STATUS_ACTIVE)
    return query.order_by(OrganizationCrew.name, OrganizationCrew.id).all()


def create_crew(*, name: str, organization_id: Optional[str] = None, commit: bool = True) -> OrganizationCrew:
    org_id = _org_id(organization_id)
    cleaned = (name or "").strip()
    if not cleaned:
        raise CrewError("Enter a crew name.")
    if len(cleaned) > 120:
        raise CrewError("Use a crew name of 120 characters or fewer.")
    existing = OrganizationCrew.query.filter_by(
        organization_id=org_id,
        name=cleaned,
    ).first()
    if existing is not None:
        if existing.status == CREW_STATUS_INACTIVE:
            raise CrewError("A retired crew already uses this name. Choose a different name.")
        raise CrewError("A crew with that name already exists. Choose another name or open it from the crew list.")
    crew = OrganizationCrew(
        organization_id=org_id,
        name=cleaned,
        status=CREW_STATUS_ACTIVE,
    )
    db.session.add(crew)
    try:
        if commit:
            db.session.commit()
        else:
            db.session.flush()
    except IntegrityError as exc:
        db.session.rollback()
        fp = f"{exc} {getattr(exc, 'orig', '')}".lower()
        if (
            "organization_crews.organization_id" in fp
            and "organization_crews.name" in fp
        ):
            raise CrewError(
                "A crew with that name already exists. Choose another name or check the crew list."
            ) from exc
        raise
    return crew


def retire_crew(crew_id: int, *, organization_id: Optional[str] = None, commit: bool = True) -> OrganizationCrew:
    claim_company(_org_id(organization_id))
    crew = get_crew(crew_id, organization_id=organization_id)
    if crew.status == CREW_STATUS_INACTIVE:
        db.session.rollback()
        return crew
    crew.status = CREW_STATUS_INACTIVE
    crew.updated_at = datetime.utcnow()
    if commit:
        db.session.commit()
    return crew


def membership_overlaps_window(member: OrganizationCrewMember, window_start: date, window_end: date) -> bool:
    if member.effective_from > window_end:
        return False
    if member.effective_to is None:
        return True
    return member.effective_to >= window_start


def users_on_crew_during_window(
    crew_id: int,
    window_start: date,
    window_end: date,
    *,
    organization_id: Optional[str] = None,
) -> list[User]:
    org_id = _org_id(organization_id)
    crew = get_crew(crew_id, organization_id=org_id)
    users = []
    seen = set()
    for member in OrganizationCrewMember.query.filter_by(
        organization_id=org_id,
        crew_id=crew.id,
    ).all():
        if not membership_overlaps_window(member, window_start, window_end):
            continue
        if member.user_id in seen:
            continue
        seen.add(member.user_id)
        if member.user is not None:
            # A person who has left (deactivated, or no longer in this company) stays on the crew for the days already worked, so
            # history is whole, and is not counted for today or any later day: they cannot be scheduled, warned or named for work
            # they will not do. Reactivating brings them back with no data change.
            if window_start >= local_today() and not _active_in_company(member.user, org_id):
                continue
            users.append(member.user)
    return users


def _active_in_company(user: User, organization_id: str) -> bool:
    if user is None or not user.is_active:
        return False
    return UserMembership.query.filter_by(user_id=user.id, organization_id=organization_id, is_active=True).first() is not None


def _periods_overlap(left_from: date, left_to: Optional[date], right_from: date, right_to: Optional[date]) -> bool:
    left_end = left_to or date.max
    right_end = right_to or date.max
    return left_from <= right_end and right_from <= left_end


STALE_CREW_RETIRED = ("This crew has been retired, so nobody can be added to it from today on. You can still record days that have "
                      "already passed by giving a last day before today.")


def add_crew_member(
    crew_id: int,
    *,
    user_id: int,
    effective_from,
    effective_to=None,
    organization_id: Optional[str] = None,
    commit: bool = True,
) -> OrganizationCrewMember:
    org_id = _org_id(organization_id)
    claim_company(org_id)
    crew = get_crew(crew_id, organization_id=org_id)
    require_active_org_user(user_id, org_id)
    start = parse_crew_date(effective_from)
    end = parse_crew_date(effective_to) if effective_to not in (None, "") else None
    if end is not None and end < start:
        raise CrewError("The last day cannot be before the first day.")
    if crew.status != CREW_STATUS_ACTIVE and (end is None or end >= local_today()):
        # A retired crew takes no new work: dates can still be added to record days that have already passed (a correction),
        # never for today or later, and never open-ended.
        db.session.rollback()
        raise CrewError(STALE_CREW_RETIRED)
    existing = OrganizationCrewMember.query.filter_by(
        organization_id=org_id,
        crew_id=crew.id,
        user_id=user_id,
    ).all()
    for row in existing:
        if _periods_overlap(row.effective_from, row.effective_to, start, end):
            raise CrewError("That person already has overlapping dates on this crew.")
    member = OrganizationCrewMember(
        organization_id=org_id,
        crew_id=crew.id,
        user_id=user_id,
        effective_from=start,
        effective_to=end,
    )
    db.session.add(member)
    if commit:
        db.session.commit()
    else:
        db.session.flush()
    return member


STALE_CREW_DATES = ("These crew dates were changed since you opened the page. Reload it to see the current dates, then make your "
                    "change again.")


def close_crew_membership(
    member_id: int,
    *,
    effective_to,
    organization_id: Optional[str] = None,
    commit: bool = True,
    crew_id: Optional[int] = None,
    seen_end=False,
) -> OrganizationCrewMember:
    """``crew_id``: the crew the page showed; a membership of another crew is not found. ``seen_end``: the last day the page showed
    ("" for none); when given, a membership that has changed since is refused, so an old page can neither move a closed end date
    nor close one that someone already reassigned. Internal callers leave both unset."""
    from app.services.company_claim import claim_company

    org_id = _org_id(organization_id)
    claim_company(org_id)
    member = OrganizationCrewMember.query.filter_by(
        id=member_id,
        organization_id=org_id,
    ).first()
    if member is None or (crew_id is not None and member.crew_id != int(crew_id)):
        raise CrewNotFoundError("Crew membership not found.")
    if seen_end is not False:
        shown = member.effective_to.isoformat() if member.effective_to else ""
        if str(seen_end or "").strip() != shown:
            raise CrewError(STALE_CREW_DATES)
    end = parse_crew_date(effective_to)
    if end < member.effective_from:
        raise CrewError("The last day cannot be before the first day.")
    others = OrganizationCrewMember.query.filter(
        OrganizationCrewMember.organization_id == org_id,
        OrganizationCrewMember.crew_id == member.crew_id,
        OrganizationCrewMember.user_id == member.user_id,
        OrganizationCrewMember.id != member.id,
    ).all()
    for row in others:
        if _periods_overlap(row.effective_from, row.effective_to, member.effective_from, end):
            raise CrewError("That person already has overlapping dates on this crew.")
    member.effective_to = end
    if commit:
        db.session.commit()
    return member


def person_counts_for_window(user_id: int, window_end: date, *, organization_id: Optional[str] = None) -> bool:
    """False for a person who has left the company when the work runs to today or later: they are not scheduled, warned or named
    for work they will not do. Work that ended before today still counts them, so what was done stays whole."""
    if window_end < local_today():
        return True
    user = db.session.get(User, int(user_id))
    return _active_in_company(user, _org_id(organization_id))
