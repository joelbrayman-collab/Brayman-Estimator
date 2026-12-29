"""PRE-M3-4 source adapter: a technician Part says where it came from, and service-call profit counts a received material once.

A part bought on a purchase order is costed by the posted RECEIPT (project_direct_cost_actuals, one per delivery); the technician's
Part entry for it is priced for the invoice but carries no cost of its own. A part from stock is costed by its entry. No separate
ledger: both numbers already exist. Everything refuses until the isolated revision is applied ("not switched on"), so the current
schema and the existing profit are unchanged. Import `app` first (a pre-existing circular import)."""
from __future__ import annotations

import json
from decimal import Decimal
from typing import Optional

import sqlalchemy as sa

from app import db
from app.services import service_job as sj
from app.services.company_claim import serialised
from app.services import service_work_orders as sw
from app.services.service_purchasing import ServicePurchasingError, _member, _one, _whole_id

CENT = Decimal("0.01")
SOURCES = ("STOCK", "PURCHASE_ORDER")


def available() -> bool:
    """True only when BOTH isolated revisions are applied (PRE-M3-3 purchasing for a call, PRE-M3-4 part source). Until then the call
    screen and the profit are exactly what they were."""
    from app.services import service_purchasing as SP

    cols = {c["name"] for c in sa.inspect(db.engine).get_columns("service_job_entries")}
    return {"part_source", "purchase_order_id", "purchase_order_line"} <= cols and SP.available()


def _need():
    if not available():
        raise ServicePurchasingError("Part sources are not switched on in this database.")


def orders_on_call(org, order_id) -> list:
    _need()
    rows = db.session.execute(sa.text(
        "SELECT id, number, status, total FROM supplier_purchase_orders WHERE organization_id = :o AND service_work_order_id = :w "
        "AND status != 'CANCELLED' ORDER BY id"), {"o": org, "w": int(order_id)}).mappings().all()
    return [dict(r) for r in rows]


def order_lines(po_id) -> list:
    row = _one("SELECT lines_json FROM supplier_purchase_orders WHERE id = :i", i=int(po_id))
    return json.loads(row["lines_json"]) if row else []


def po_choices(org, order_id) -> list:
    """What the Office screen offers for a part bought on a purchase order: each live order on the call with its lines."""
    out = []
    for po in orders_on_call(org, order_id):
        lines = [{"number": int(l["number"]), "description": l.get("description") or f"Line {l['number']}", "quantity": l["quantity"]}
                 for l in order_lines(po["id"])]
        out.append({**po, "lines": lines})
    return out


@serialised
def approve_part(org, order_id, entry_id, *, user, unit_price, source: str, purchase_order_id: Optional[int] = None,
                 purchase_order_line: Optional[int] = None, unit_cost=None) -> None:
    """Approve one technician Part and say where it came from, in ONE transaction. STOCK needs a cost each; PURCHASE_ORDER takes its cost
    from the posted receipts, so the entry's own cost is nil and cannot be counted again."""
    _need()
    _member(user, org, office=True)
    if source not in SOURCES:
        raise ServicePurchasingError("Say where this part came from: stock, or the purchase order it was bought on.")
    order = sw.get(org, order_id)
    entry = sj.entry_or_error(org, order.id, entry_id)
    if entry.kind != sj.KIND_PART:
        raise ServicePurchasingError("Only a part has a source.")
    po = None
    if source == "PURCHASE_ORDER":
        po = _one("SELECT id, status, service_work_order_id, organization_id FROM supplier_purchase_orders WHERE id = :i",
                  i=_whole_id(purchase_order_id, "That purchase order"))
        if po is None or po["organization_id"] != org or po["service_work_order_id"] != order.id or po["status"] == "CANCELLED":
            raise ServicePurchasingError("Choose a purchase order that is on this service call.")
        unit_cost = "0"                                              # a purchase-order part is costed by its posted receipts, once
        lines = order_lines(po["id"])
        if len(lines) == 1:
            line_no = int(lines[0]["number"])                     # the only line is not a guess
            if purchase_order_line not in (None, "") and _whole_id(purchase_order_line, "That line") != line_no:
                raise ServicePurchasingError("That line is not on this purchase order.")
        else:
            wanted = _whole_id(purchase_order_line, "That line") if str(purchase_order_line if purchase_order_line is not None else "").strip() else None
            line_no = next((int(l["number"]) for l in lines if int(l["number"]) == wanted), None)
            if line_no is None:
                raise ServicePurchasingError("This purchase order has more than one line. Choose which line this part was bought on.")
        ordered = Decimal(str(next(l["quantity"] for l in lines if int(l["number"]) == line_no)))
        used = Decimal(str(entry.quantity)) + sum((Decimal(str(r[0])) for r in db.session.execute(sa.text(
            "SELECT quantity FROM service_job_entries WHERE organization_id = :o AND work_order_id = :w AND purchase_order_id = :p "
            "AND purchase_order_line = :l AND status = 'APPROVED' AND id != :i"),
            {"o": org, "w": order.id, "p": po["id"], "l": line_no, "i": entry.id}).all()), Decimal("0"))
        if used > ordered:
            raise ServicePurchasingError(f"That purchase order line ordered {ordered}; the parts approved against it would be {used}.")
    elif purchase_order_id not in (None, "") or purchase_order_line not in (None, ""):
        raise ServicePurchasingError("A part from stock has no purchase order.")
    else:
        # a part from stock is costed by its own entry, so the cost must be typed: a blank is not a zero cost
        if unit_cost is None or not str(unit_cost).strip():
            raise ServicePurchasingError("Enter what this part cost each (0 if it was free). Nothing was recorded.")
        from app.services.money_input import parse_decimal
        from app.services.service_work_orders import ServiceError
        try:
            unit_cost = str(parse_decimal(unit_cost, "Cost each", allow_zero=True, currency=True))
        except ServiceError as exc:
            raise ServicePurchasingError(str(exc)) from exc
    if source != "PURCHASE_ORDER":
        line_no = None
    try:
        db.session.execute(sa.text("UPDATE service_job_entries SET part_source = :s, purchase_order_id = :p, purchase_order_line = :l "
                                   "WHERE id = :i AND status = 'SUBMITTED'"),
                           {"s": source, "p": po["id"] if po else None, "l": line_no, "i": entry.id})
        sj.review_entry(org, order.id, entry.id, user=user, approve=True, unit_cost=unit_cost, unit_price=unit_price)
    except Exception:
        db.session.rollback()
        raise


def _plain(d) -> str:
    return format(Decimal(d).normalize(), "f")


def receipts_cost(org, order_id) -> Decimal:
    return sum((Decimal(str(r[0])) for r in db.session.execute(sa.text(
        "SELECT amount FROM project_direct_cost_actuals WHERE organization_id = :o AND service_work_order_id = :w AND cost_class = 'material'"),
        {"o": org, "w": int(order_id)}).all()), Decimal("0")).quantize(CENT)


def coverage(org, order_id) -> list:
    """For each purchase-order line a technician used: how much was used (approved parts), how much has been CONFIRMED received, and how
    much of that has been POSTED to cost. Nothing is matched by guesswork: a part carries its order and line."""
    totals: dict = {}                       # summed here as exact Decimals: a database SUM adds floats (0.1 + 0.2 is not 0.3)
    for r in db.session.execute(sa.text(
            "SELECT purchase_order_id AS po, purchase_order_line AS line, quantity FROM service_job_entries "
            "WHERE organization_id = :o AND work_order_id = :w AND status = 'APPROVED' AND kind = 'PART' AND purchase_order_id IS NOT NULL"),
            {"o": org, "w": int(order_id)}).mappings().all():
        key = (r["po"], r["line"])
        totals[key] = totals.get(key, Decimal("0")) + Decimal(str(r["quantity"]))
    used = [{"po": k[0], "line": k[1], "qty": v} for k, v in totals.items()]
    posted_ids = {r[0] for r in db.session.execute(sa.text(
        "SELECT delivery_confirmation_id FROM project_direct_cost_actuals WHERE organization_id = :o AND service_work_order_id = :w "
        "AND delivery_confirmation_id IS NOT NULL"), {"o": org, "w": int(order_id)}).all()}
    out = []
    for u in used:
        confirmed = posted = Decimal("0")
        for d in db.session.execute(sa.text("SELECT id, lines_json FROM delivery_confirmations WHERE organization_id = :o AND order_id = :p"),
                                    {"o": org, "p": u["po"]}).mappings().all():
            for line in json.loads(d["lines_json"]):
                if u["line"] is not None and int(line["number"]) != int(u["line"]):
                    continue
                good = max(Decimal(str(line["received"])) - Decimal(str(line.get("damaged") or "0")), Decimal("0"))
                confirmed += good
                if d["id"] in posted_ids:
                    posted += good
        out.append({"purchase_order_id": u["po"], "line": u["line"], "used": u["qty"], "confirmed": confirmed, "posted": posted})
    return out


def profit(org, order_id) -> dict:
    """The call's profit: the one service_job.profit, which applies the receipts through ``apply_receipts`` below."""
    return sj.profit(org, order_id)


def apply_receipts(org, order_id, base) -> dict:
    """Turn the existing profit into the receipt-aware one: every received material counted once, and a definitive profit only when
    what was used on purchase orders is covered by what was received AND posted. Until then INCOMPLETE, no profit. It never calls
    service_job.profit (that calls it), so summary, close-out and the call page cannot disagree or recurse. Without the revisions,
    the base profit unchanged."""
    if not available():
        return base
    receipts = receipts_cost(org, order_id)
    out = {**base, "receipts_cost": receipts, "parts_cost": (Decimal(base["parts_cost"]) + receipts).quantize(CENT)}
    if base["state"] != "OK":
        return out
    gaps = []
    for c in coverage(org, order_id):
        if c["used"] > c["posted"]:
            confirmed_enough = c["confirmed"] >= c["used"]
            gaps.append({"reason": "RECEIPT_NOT_POSTED" if confirmed_enough else "RECEIVED_LESS_THAN_USED",
                         "purchase_orders": [c["purchase_order_id"]], "line": c["line"], "used": c["used"], "received": c["confirmed"],
                         "posted": c["posted"],
                         "words": ("A part was bought on a purchase order whose delivery has not been posted to cost yet." if confirmed_enough else
                                   f"{_plain(c['used'])} were used but only {_plain(c['posted'])} have been received and posted to cost on that purchase order.")})
    if receipts > 0:
        loose = db.session.execute(sa.text(
            "SELECT COUNT(*) FROM service_job_entries WHERE organization_id = :o AND work_order_id = :w AND status = 'APPROVED' AND kind = 'PART' "
            "AND part_source IS NULL"), {"o": org, "w": int(order_id)}).scalar()
        if loose:
            gaps.append({"reason": "PART_SOURCE_MISSING", "words": "A part was approved before it said where it came from, so its cost cannot be told apart "
                                                                    "from the received material."})
    if gaps:
        for k in ("profit", "margin", "total_cost"):
            out.pop(k, None)
        return {**out, "state": "INCOMPLETE", "gaps": gaps}
    cost = (Decimal(base["labour_cost"]) + out["parts_cost"]).quantize(CENT)
    revenue = Decimal(base["revenue"])
    return {**out, "total_cost": cost, "profit": revenue - cost, "margin": (revenue - cost) / revenue if revenue else None}


def part_sources(org, order_id) -> dict:
    """entry id -> where an approved part came from, for the call screen (empty when the revisions are not applied)."""
    if not available():
        return {}
    out = {}
    for r in db.session.execute(sa.text(
            "SELECT e.id, e.part_source, e.purchase_order_id, e.purchase_order_line, p.number FROM service_job_entries e "
            "LEFT JOIN supplier_purchase_orders p ON p.id = e.purchase_order_id WHERE e.organization_id = :o AND e.work_order_id = :w "
            "AND e.kind = 'PART'"), {"o": org, "w": int(order_id)}).mappings().all():
        out[r["id"]] = ({"words": "from stock"} if r["part_source"] == "STOCK" else
                        {"words": f"bought on {r['number']} line {r['purchase_order_line']}"} if r["part_source"] == "PURCHASE_ORDER" else {"words": None})
    return out


def field_orders(org, order_id) -> list:
    """What the crew confirms on the phone: each live purchase order on THIS call, by line, with what is still to come. No prices and
    no costs: the Field wage and cost wall holds."""
    from app.services import service_purchasing as SP

    if not available():
        return []
    out = []
    for po in orders_on_call(org, order_id):
        if po["status"] not in SP.OPEN_PO:
            continue
        got = SP.received_by_line(po["id"])
        lines = []
        for l in order_lines(po["id"]):
            n = int(l["number"])
            ordered = Decimal(str(l["quantity"]))
            lines.append({"number": n, "description": l.get("description") or f"Line {n}", "ordered": _plain(ordered),
                          "received": _plain(got.get(n, Decimal("0"))), "left": _plain(max(ordered - got.get(n, Decimal("0")), Decimal("0")))})
        out.append({"id": po["id"], "number": po["number"], "lines": lines})
    return out


def deliveries(org, order_id) -> list:
    """What the office sees: each delivery confirmed on this call, whether its cost is posted, and what it will post."""
    from app.services import service_purchasing as SP

    if not available():
        return []
    posted = {r[0] for r in db.session.execute(sa.text(
        "SELECT delivery_confirmation_id FROM project_direct_cost_actuals WHERE organization_id = :o AND service_work_order_id = :w "
        "AND delivery_confirmation_id IS NOT NULL"), {"o": org, "w": int(order_id)}).all()}
    out = []
    for d in db.session.execute(sa.text(
            "SELECT d.id, d.order_id, d.lines_json, d.note, d.confirmed_by_name, d.confirmed_at, p.number FROM delivery_confirmations d "
            "JOIN supplier_purchase_orders p ON p.id = d.order_id WHERE d.organization_id = :o AND d.service_work_order_id = :w ORDER BY d.id"),
            {"o": org, "w": int(order_id)}).mappings().all():
        out.append({"id": d["id"], "order": d["number"], "by": d["confirmed_by_name"], "at": d["confirmed_at"], "note": d["note"],
                    "lines": [{"number": int(l["number"]), "received": _plain(Decimal(str(l["received"])))} for l in json.loads(d["lines_json"])],
                    "posted": d["id"] in posted, "amount": SP.delivery_amount(d["order_id"], d["id"])})
    return out
