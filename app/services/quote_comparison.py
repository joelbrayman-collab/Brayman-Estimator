"""Read-only comparison of the supplier quotes returned for one project.

Lines are matched by the request line key (the same material in the same request family). Nothing
is recorded, approved or priced here. Totals count only what the supplier actually priced.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Dict, List


def _num(value):
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None


def live_records(organization_id: str, project_id: int, records: List[Dict]) -> List[Dict]:
    """Only quotes still standing: the supplier's share must be this company's, on this job, and still RETURNED.

    A withdrawn or superseded request (or a quote replaced by a newer one) is history, not a price to compare."""
    from app.models import SupplierRequestShare
    from app.services.supplier_hub import SHARE_RETURNED

    numbers = {r.get("supplier_share_number") for r in records if r.get("supplier_share_number")}
    if not numbers:
        return []
    live = {s.number for s in SupplierRequestShare.query.filter(
        SupplierRequestShare.organization_id == organization_id, SupplierRequestShare.project_id == project_id,
        SupplierRequestShare.number.in_(numbers), SupplierRequestShare.status == SHARE_RETURNED).all()}
    return [r for r in records if r.get("supplier_share_number") in live]


def _short(source) -> str:
    """The supplier and request number out of "entered in CalibraytAI by the supplier (Name, SRQ-...)": what a phone can show."""
    found = re.search(r"\((.*)\)\s*$", str(source or ""))
    return found.group(1).strip() if found and found.group(1).strip() else str(source or "")


def _expired(value) -> bool:
    try:
        return bool(value) and date.fromisoformat(str(value)[:10]) < date.today()
    except ValueError:
        return False


def compare_responses(records: List[Dict]) -> Dict:
    suppliers = []
    for record in records:
        suppliers.append(
            {
                "response_id": record.get("response_id"),
                "label": _short(record.get("source") or record.get("response_id")),
                "full_label": record.get("source") or record.get("response_id"),
                "valid_until": record.get("valid_until"),
                "expired": _expired(record.get("valid_until")),
                "total": _num(record.get("recordable_quoted_total")),
            }
        )
    lines: Dict[str, Dict] = {}
    for index, record in enumerate(records):
        for row in record.get("rows") or ():
            key = row.get("key") or row.get("description")
            entry = lines.setdefault(
                key,
                {"key": key, "description": row.get("description"), "qty": row.get("purchasing_quantity"),
                 "unit": row.get("purchasing_unit"), "cells": {}},
            )
            net = _num(row.get("net_price"))
            entry["cells"][index] = {
                "net": net, "total": _num(row.get("line_value")), "sku": (row.get("answers") or {}).get("sku"),
                "unit": row.get("purchasing_unit"), "qty": row.get("purchasing_quantity"),
                "expired": suppliers[index]["expired"], "valid_until": suppliers[index]["valid_until"],
            }
    for entry in lines.values():
        # Only live prices in one and the same unit are ranked: an expired quote or a different unit is never "lowest".
        ranked = [c for c in entry["cells"].values() if c["net"] is not None and not c["expired"]]
        units = {(c["unit"] or "").strip().upper() for c in ranked}
        entry["unit_mismatch"] = len(units) > 1
        # The line's own quantity label is shown only when every supplier priced the same quantity in the same unit;
        # otherwise each supplier's cell carries its own quantity and unit (an expired quote keeps its own label).
        bases = {((c["unit"] or "").strip().upper(), str(c["qty"])) for c in entry["cells"].values() if c["net"] is not None}
        entry["bases_differ"] = len(bases) > 1
        nets = [c["net"] for c in ranked]
        low = min(nets) if len(nets) > 1 and not entry["unit_mismatch"] else None
        for c in entry["cells"].values():
            c["lowest"] = low is not None and c in ranked and c["net"] == low
    return {"suppliers": suppliers, "lines": list(lines.values())}
