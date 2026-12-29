"""V2-033: a starter service pricebook for each trade, as ordinary pricebook (cost item) rows the company then edits.

Rules: it only ADDS rows whose code the company does not already have, so it never changes, re-prices or re-activates an item
a company already owns, and pressing it twice adds nothing the second time. Rows belong to one company. The prices are
placeholders to be edited to the company's own costs ("Starter price"). No schema change: they are cost_items rows."""
from __future__ import annotations

from decimal import Decimal
from typing import Dict, List

from app import db
from app.models.cost_item import CostItem

NOTE = "Starter price: edit it to your own cost and markup."

# (code, name, category, unit, cost, markup percent). Service items are flat-rate menu items; Material items are parts.
STARTER = {
    "electrical": [
        ("EL-SVC-CALL", "Service call, first hour", "Service", "ea", "65.00", "100"),
        ("EL-PANEL-200", "Replace 200A panel", "Service", "ea", "800.00", "50"),
        ("EL-OUTLET", "Replace outlet", "Service", "ea", "18.00", "150"),
        ("EL-GFCI", "Install GFCI outlet", "Service", "ea", "32.00", "150"),
        ("EL-OUTLET-MAT", "Duplex outlet", "Material", "ea", "4.50", "40"),
        ("EL-WIRE-14-2", "14/2 NMD wire", "Material", "m", "1.10", "40"),
    ],
    "plumbing": [
        ("PL-SVC-CALL", "Service call, first hour", "Service", "ea", "65.00", "100"),
        ("PL-DRAIN-MAIN", "Clear main drain", "Service", "ea", "140.00", "100"),
        ("PL-HWT-40", "Install hot water tank", "Service", "ea", "900.00", "40"),
        ("PL-SHUTOFF", "Replace shutoff valve", "Service", "ea", "55.00", "120"),
        ("PL-FAUCET", "Replace kitchen faucet", "Service", "ea", "120.00", "80"),
        ("PL-FITTING", "Fittings and fasteners", "Material", "lot", "12.00", "50"),
    ],
    "hvac": [
        ("HV-SVC-CALL", "Service call, first hour", "Service", "ea", "70.00", "100"),
        ("HV-IGNITER", "Replace furnace igniter", "Service", "ea", "70.00", "120"),
        ("HV-TUNEUP", "Furnace tune-up", "Service", "ea", "85.00", "100"),
        ("HV-FILTER", "Furnace filter", "Material", "ea", "9.00", "60"),
        ("HV-THERMOSTAT", "Replace thermostat", "Service", "ea", "90.00", "80"),
    ],
    "painting": [
        ("PT-ROOM", "Paint one room (walls)", "Service", "ea", "260.00", "60"),
        ("PT-CEILING", "Paint ceiling", "Service", "ea", "120.00", "60"),
        ("PT-PAINT-GAL", "Paint, one gallon", "Material", "ea", "42.00", "35"),
    ],
    "framing": [
        ("FR-DOOR-REHANG", "Re-hang a door", "Service", "ea", "90.00", "100"),
        ("FR-WALL-LF", "Frame interior wall", "Service", "m", "28.00", "60"),
        ("FR-LUMBER-2X4", "2x4 stud", "Material", "ea", "4.20", "30"),
    ],
}


def trades() -> List[str]:
    return sorted(STARTER)


def install(org: str, trade_key: str) -> Dict[str, int]:
    """Add the starter rows of one trade that this company lacks. Returns {"added": n, "kept": n}."""
    rows = STARTER.get(trade_key)
    if rows is None:
        raise ValueError(f"No starter pricebook for trade '{trade_key}'.")
    have = {c.code for c in CostItem.query.filter_by(organization_id=org).all()}
    added = kept = 0
    for code, name, category, unit, cost, markup in rows:
        if code in have:
            kept += 1
            continue
        db.session.add(CostItem(organization_id=org, code=code, name=name, category=category, unit=unit,
                                unit_cost=Decimal(cost), default_markup_percent=Decimal(markup), description=NOTE, is_active=True))
        added += 1
    db.session.commit()
    return {"added": added, "kept": kept}


def install_for_company(org: str) -> Dict[str, Dict[str, int]]:
    """The starter rows of every trade the company has enabled (and only those)."""
    from app.services import trade_profiles as tp

    out = {}
    for profile in tp.enabled_profiles(org):
        if profile.key in STARTER:
            out[profile.key] = install(org, profile.key)
    return out
