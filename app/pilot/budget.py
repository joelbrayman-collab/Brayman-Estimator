"""The separate PILOT budget (PILOT-003 D2): US$10 per month to start, configurable, enforced BEFORE each provider call.

It writes only ``pilot_usage``. It never touches the estimating assistant's budget (``estimate_preparation``),
which keeps its own cap and table. Raising the cap is an owner decision made by setting PILOT_MONTHLY_CAP_CENTS.
"""

import os
from datetime import datetime
from decimal import Decimal

from app import db
from app.models.pilot import PilotUsage
from pilot_core.contracts import Actor, PilotError

DEFAULT_CAP_CENTS = 1000
MSG_OFF = "PILOT isn't turned on for this workspace yet."
MSG_SPENT = "PILOT has reached this month's usage limit. Your conversations are saved and it will be back next month."


def enabled() -> bool:
    return os.environ.get("PILOT_ENABLED") == "1"


def monthly_cap_cents(org):
    from app.services.scoped_settings import get_setting
    try:
        limit = max(0, int(os.environ.get("PILOT_MONTHLY_CAP_CENTS", DEFAULT_CAP_CENTS)))
        local = get_setting("pilot.monthly_cap_cents", organization_id=org, default=limit)
        return min(local, limit) if type(local) is int and local >= 0 else 0
    except ValueError:
        return 0


def spent_this_month_cents(organization_id: str) -> int:
    start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = (db.session.query(db.func.coalesce(db.func.sum(PilotUsage.cost_cents), 0))
             .filter(PilotUsage.organization_id == organization_id, PilotUsage.created_at >= start).scalar())
    return int(total or 0)


def check(actor: Actor) -> None:
    """The engine's ``budget_check``: raises a plain PilotError and the provider is never called."""
    if not enabled():
        raise PilotError(MSG_OFF, "pilot_off")
    if spent_this_month_cents(actor.tenant_id) >= monthly_cap_cents(actor.tenant_id):
        raise PilotError(MSG_SPENT, "budget_exhausted")


def cost_cents(tokens_in: int, tokens_out: int, rate_in_per_m, rate_out_per_m) -> int:
    dollars = (Decimal(tokens_in) * Decimal(str(rate_in_per_m)) + Decimal(tokens_out) * Decimal(str(rate_out_per_m))) / Decimal(1_000_000)
    return int((dollars * 100).to_integral_value(rounding="ROUND_CEILING"))


def reserve(actor):
    """Serialize by company, then hold the remaining allowance during one gateway call."""
    from sqlalchemy import text
    from app.models.organization import Organization
    try:
        if db.engine.dialect.name == "sqlite":
            db.session.execute(text("BEGIN IMMEDIATE"))
        org = Organization.query.filter_by(id=actor.tenant_id).with_for_update().one()
        check(actor)
        remaining = monthly_cap_cents(org.id) - spent_this_month_cents(org.id)
        hold = PilotUsage(organization_id=org.id, user_id=actor.user_id,
                          model=":reserved", cost_cents=remaining)
        db.session.add(hold)
        db.session.flush()
        key = hold.id
        db.session.commit()
        return key
    except Exception:
        db.session.rollback()
        raise


def settle(actor, key, model, tin, tout, cents):
    where = PilotUsage.query.filter_by(id=key, organization_id=actor.tenant_id,
                                       user_id=actor.user_id, model=":reserved")
    if min(tin, tout, cents) < 0 or not where.filter(PilotUsage.cost_cents >= cents).update(
            dict(model="gateway:" + model[:110], input_tokens=tin, output_tokens=tout, cost_cents=cents)):
        db.session.rollback()
        raise PilotError(MSG_SPENT, "budget_exhausted")
    db.session.commit()


def release(actor, key):
    PilotUsage.query.filter_by(id=key, organization_id=actor.tenant_id,
                               user_id=actor.user_id, model=":reserved").delete()
    db.session.commit()
