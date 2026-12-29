"""Trade Profiles (V2 P1): configure what a company sees and defaults by trade, as data.

Rules (directive P1): stable keys; a company may enable several trades and the visible set is the union without duplicates;
exactly one primary at a time; changing the set never removes access to existing job content and never elevates
authorization. Starter profiles are reference data seeded idempotently.
"""
import json
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional

from app import db
from app.models.trade_profile import OrganizationTradeProfile, TradeProfile

CONFIG_LISTS = ("calculators", "catalogues", "templates", "dashboards", "sections")


class TradeProfileError(Exception):
    def __init__(self, code: str, message: Optional[str] = None):
        super().__init__(message or code)
        self.code = code


# Starter reference profiles. Framing, roofing, HVAC and painting are addable by configuration only: a new entry here (or a
# row added later) is all it takes, with no code branch anywhere.
STARTER_PROFILES = (
    ("general_contractor", "General contractor", {"calculators": ["concrete_slab", "stairs", "icf", "framing", "roofing"],
        "catalogues": ["building_materials"], "templates": ["construction_proposal"], "dashboards": ["projects"],
        "sections": ["projects", "estimates", "change_orders"]}),
    ("electrical", "Electrical", {"calculators": ["wire_size", "voltage_drop"], "catalogues": ["electrical"],
        "templates": ["service_quote"], "dashboards": ["service_calls"], "sections": ["service", "quotes"]}),
    ("plumbing", "Plumbing", {"calculators": ["pipe_sizing"], "catalogues": ["plumbing"], "templates": ["service_quote"],
        "dashboards": ["service_calls"], "sections": ["service", "quotes"]}),
    ("steel", "Steel and fabrication", {"calculators": ["steel_weight"], "catalogues": ["steel"],
        "templates": ["construction_proposal"], "dashboards": ["projects"], "sections": ["projects", "estimates"]}),
    ("framing", "Framing", {"calculators": ["framing"], "catalogues": ["lumber"], "templates": ["construction_proposal"],
        "dashboards": ["projects"], "sections": ["projects", "estimates"]}),
    ("roofing", "Roofing", {"calculators": ["roofing"], "catalogues": ["roofing"], "templates": ["construction_proposal"],
        "dashboards": ["projects"], "sections": ["projects", "estimates"]}),
    ("hvac", "HVAC", {"calculators": ["duct_sizing"], "catalogues": ["hvac"], "templates": ["service_quote"],
        "dashboards": ["service_calls"], "sections": ["service", "quotes"]}),
    ("painting", "Painting", {"calculators": ["paint_coverage"], "catalogues": ["painting"],
        "templates": ["service_quote"], "dashboards": ["projects"], "sections": ["projects", "quotes"]}),
)


def seed_starter_profiles() -> List[TradeProfile]:
    """Create the starter profiles that do not yet exist. Never edits one that does (an owner may have adapted it)."""
    out = []
    for key, name, config in STARTER_PROFILES:
        row = TradeProfile.query.filter_by(key=key).first()
        if row is None:
            row = TradeProfile(key=key, name=name, config_json=json.dumps(config, sort_keys=True))
            db.session.add(row)
            db.session.flush()
        out.append(row)
    return out


def _profile(key: str) -> TradeProfile:
    row = TradeProfile.query.filter_by(key=key).first()
    if row is None or not row.is_active:
        raise TradeProfileError("UNKNOWN_TRADE", f"No active trade profile {key!r}")
    return row


def _active(rows: Iterable[OrganizationTradeProfile], on: date) -> List[OrganizationTradeProfile]:
    return [r for r in rows if r.active_from <= on and (r.active_to is None or on <= r.active_to)]


def _org_rows(organization_id: str) -> List[OrganizationTradeProfile]:
    return OrganizationTradeProfile.query.filter_by(organization_id=organization_id).all()


def enabled_profiles(organization_id: str, on: Optional[date] = None) -> List[TradeProfile]:
    on = on or date.today()
    seen, out = set(), []
    for r in sorted(_active(_org_rows(organization_id), on), key=lambda r: (not r.is_primary, r.id)):
        if r.trade_profile_id not in seen and r.trade_profile.is_active:
            seen.add(r.trade_profile_id)
            out.append(r.trade_profile)
    return out


def primary_profile(organization_id: str, on: Optional[date] = None) -> Optional[TradeProfile]:
    on = on or date.today()
    for r in _active(_org_rows(organization_id), on):
        if r.is_primary:
            return r.trade_profile
    return None


def enable_trade(organization_id: str, key: str, *, user_id: Optional[int] = None, primary: bool = False,
                 on: Optional[date] = None) -> OrganizationTradeProfile:
    """Enable ``key`` for the company (idempotent). The first trade a company enables becomes its primary."""
    on = on or date.today()
    profile = _profile(key)
    rows = _org_rows(organization_id)
    live = _active(rows, on)
    existing = next((r for r in live if r.trade_profile_id == profile.id), None)
    if existing is None:
        # The trade was turned off on the day it started (an empty period): turning it back on the same day reopens that row.
        # A second row for the same trade and start day would break the unique key; earlier history is never rewritten.
        existing = next((r for r in rows if r.trade_profile_id == profile.id and r.active_from == on), None)
        if existing is not None:
            existing.active_to = None
            live = live + [existing]
    if existing is None:
        existing = OrganizationTradeProfile(organization_id=organization_id, trade_profile_id=profile.id,
                                            active_from=on, is_primary=False, created_by_user_id=user_id)
        db.session.add(existing)
        db.session.flush()
        live = live + [existing]
    if primary or not any(r.is_primary for r in live if r is not existing):
        _make_primary(live, existing)
    db.session.flush()
    return existing


def _make_primary(live: List[OrganizationTradeProfile], chosen: OrganizationTradeProfile) -> None:
    for r in live:
        r.is_primary = r is chosen


def set_primary(organization_id: str, key: str, *, on: Optional[date] = None) -> None:
    on = on or date.today()
    profile = _profile(key)
    live = _active(_org_rows(organization_id), on)
    chosen = next((r for r in live if r.trade_profile_id == profile.id), None)
    if chosen is None:
        raise TradeProfileError("NOT_ENABLED", "Enable the trade before making it primary")
    _make_primary(live, chosen)
    db.session.flush()


def disable_trade(organization_id: str, key: str, *, on: Optional[date] = None) -> None:
    """End the trade as of ``on``. History stays; existing job content stays reachable. The primary moves to the oldest
    remaining enabled trade, or the company has none."""
    on = on or date.today()
    profile = _profile(key)
    live = _active(_org_rows(organization_id), on)
    row = next((r for r in live if r.trade_profile_id == profile.id), None)
    if row is None:
        return
    row.active_to = on - timedelta(days=1)  # no longer active on `on`; every earlier day keeps its history
    was_primary = row.is_primary
    row.is_primary = False
    rest = [r for r in live if r is not row]
    if was_primary and rest:
        _make_primary(rest, min(rest, key=lambda r: r.id))
    db.session.flush()


def configuration(organization_id: str, on: Optional[date] = None) -> Dict[str, List[str]]:
    """The union of every enabled trade's configuration, in a stable order, without duplicates."""
    merged: Dict[str, List[str]] = {k: [] for k in CONFIG_LISTS}
    for profile in enabled_profiles(organization_id, on):
        try:
            cfg = json.loads(profile.config_json or "{}")
        except ValueError:
            cfg = {}
        for k in CONFIG_LISTS:
            for item in cfg.get(k, []):
                if item not in merged[k]:
                    merged[k].append(item)
    return merged


def is_visible(organization_id: str, kind: str, item: str, on: Optional[date] = None) -> bool:
    """Whether ``item`` of ``kind`` (calculators, catalogues, ...) is shown. A company with no trade enabled sees
    everything, which is the current Brayman behaviour, so nothing existing disappears."""
    if not enabled_profiles(organization_id, on):
        return True
    return item in configuration(organization_id, on).get(kind, [])
