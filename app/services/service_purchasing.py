"""PRE-M3-3: purchasing for ONE scoped work target (a project OR a service call), as an isolated source adapter.

Nothing here touches the active migration chain. Today every purchasing row belongs to a project, and ``target_of`` reads it that
way. The service-call operations need the isolated revision (migrations/pre_m3/pre_m3_3_service_purchasing.py, rehearsed on a
disposable database only): until its columns exist ``available()`` is False and every service operation refuses, so no live
database can be written through here by accident. The project case (supplier_hub, procurement_gate, delivery_confirmations,
package_controls) is not changed and not called from here.

Chain, each step company-scoped and replay-safe: requirement -> supplier request (share) -> approved quote -> purchase order ->
delivery confirmation (partial allowed) -> posted cost for what arrived. Commitment is the order total; posted cost is only what
was confirmed received, once per delivery; the open commitment is the difference. A service call never needs a project."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

import sqlalchemy as sa

from app import db

KIND_PROJECT, KIND_SERVICE_CALL = "PROJECT", "SERVICE_CALL"
TABLES = ("material_requirements", "supplier_request_shares", "supplier_purchase_orders", "delivery_confirmations",
          "project_direct_cost_actuals")
CENT = Decimal("0.01")
OPEN_PO = ("PLACED", "CONFIRMED", "PROBLEM")


class ServicePurchasingError(ValueError):
    """The target is missing, ambiguous, in another company, or the step is not allowed."""


@dataclass(frozen=True)
class PurchasingTarget:
    kind: str
    id: int
    organization_id: str

    def columns(self) -> dict:
        return {"project_id": self.id if self.kind == KIND_PROJECT else None,
                "service_work_order_id": self.id if self.kind == KIND_SERVICE_CALL else None}


def one_target(*, organization_id: str, project_id=None, service_work_order_id=None) -> PurchasingTarget:
    """Exactly one of a project or a service call, verified in the company through its parent record."""
    given = [(k, v) for k, v in ((KIND_PROJECT, project_id), (KIND_SERVICE_CALL, service_work_order_id)) if v is not None]
    if len(given) != 1:
        raise ServicePurchasingError("Choose exactly one of a project or a service call.")
    kind, ident = given[0]
    if kind == KIND_PROJECT:
        from app.models.project import Project
        parent = db.session.get(Project, int(ident))
    else:
        from app.models.service_work_order import ServiceWorkOrder
        parent = db.session.get(ServiceWorkOrder, int(ident))
    if parent is None or parent.organization_id != organization_id:
        raise ServicePurchasingError("That record was not found in this company.")
    return PurchasingTarget(kind=kind, id=int(ident), organization_id=parent.organization_id)


def target_of(row) -> PurchasingTarget:
    """The target of an existing requirement, request, order, delivery or posted cost. Old readers need no change."""
    return one_target(organization_id=row.organization_id, project_id=getattr(row, "project_id", None),
                      service_work_order_id=getattr(row, "service_work_order_id", None))


def project_of(row):
    """The project a purchasing row is for, or None when it is for a service call (callers must not assume it is set)."""
    from app.models.project import Project
    pid = getattr(row, "project_id", None)
    return db.session.get(Project, pid) if pid else None


def available() -> bool:
    """True only on a database that has the isolated revision (a disposable rehearsal database)."""
    inspector = sa.inspect(db.engine)
    names = set(inspector.get_table_names())
    return all(t in names and "service_work_order_id" in {c["name"] for c in inspector.get_columns(t)} for t in TABLES) \
        and "delivery_confirmation_id" in {c["name"] for c in inspector.get_columns("project_direct_cost_actuals")}


def _need():
    if not available():
        raise ServicePurchasingError("Purchasing for a service call is not switched on in this database.")


def _service_target(target: PurchasingTarget) -> PurchasingTarget:
    _need()
    if target.kind != KIND_SERVICE_CALL:
        raise ServicePurchasingError("This step is for a service call. Projects use the existing purchasing screens.")
    return one_target(organization_id=target.organization_id, service_work_order_id=target.id)


def _member(user, organization_id, *, office: bool):
    """A signed-in person with a membership in THIS company. Office steps refuse field-only crew; the crew may confirm a delivery."""
    from app.models.user import UserMembership
    from app.services.access_domains import user_is_field_only

    if user is None or not getattr(user, "id", None):
        raise ServicePurchasingError("Sign in first.")
    if UserMembership.query.filter_by(user_id=user.id, organization_id=organization_id).first() is None:
        raise ServicePurchasingError("That record was not found in this company.")
    if office and user_is_field_only(user, organization_id):
        raise ServicePurchasingError("Only the office can do this.")
    return getattr(user, "display_name", None) or getattr(user, "email", "") or "User"


def _now():
    return datetime.utcnow()


def guarded(fn):
    """Any refusal or failure rolls the session back, so the lock a claim took is released and nothing half-done is kept."""
    import functools

    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except BaseException:
            db.session.rollback()
            raise
    return run


def _one(sql, **p):
    return db.session.execute(sa.text(sql), p).mappings().first()


def _all(sql, **p):
    return db.session.execute(sa.text(sql), p).mappings().all()


def _number(table: str, organization_id: str, prefix: str) -> str:
    stem = f"{prefix}-{_now().year}-"
    highest = 0
    for r in _all(f"SELECT number FROM {table} WHERE organization_id = :o AND number LIKE :s", o=organization_id, s=stem + "%"):
        try:
            highest = max(highest, int(r["number"].rsplit("-", 1)[1]))
        except (ValueError, IndexError):
            pass
    return f"{stem}{highest + 1:04d}"


def _claim(table: str, ident: int, organization_id: str):
    """One durable claim before acting (a no-op write that takes the write/row lock), then re-read."""
    db.session.execute(sa.text(f"UPDATE {table} SET id = id WHERE id = :i AND organization_id = :o"), {"i": ident, "o": organization_id})
    row = _one(f"SELECT * FROM {table} WHERE id = :i AND organization_id = :o", i=ident, o=organization_id)
    if row is None:
        raise ServicePurchasingError("That record was not found in this company.")
    return row


# ------------------------------------------------------------------------------------------------------ requirement
def add_requirement(target: PurchasingTarget, *, user, canonical_material_id: int, quantity, uom: str, note: str = ""):
    """A supplier-neutral requirement for the service call. The same material, unit and note again returns the same one."""
    t = _service_target(target)
    who = _member(user, t.organization_id, office=True)
    qty = Decimal(str(quantity))
    if qty <= 0:
        raise ServicePurchasingError("The quantity must be above zero.")
    if uom not in ("EA", "LF", "SF", "BF", "M3", "PKG"):
        raise ServicePurchasingError("Choose a unit from the list.")
    note = (note or "").strip() or None
    db.session.execute(sa.text("UPDATE service_work_orders SET id = id WHERE id = :i AND organization_id = :o"), {"i": t.id, "o": t.organization_id})
    same = _one("SELECT * FROM material_requirements WHERE organization_id = :o AND service_work_order_id = :w AND "
                "canonical_material_id = :m AND canonical_uom = :u AND quantity = :q AND COALESCE(note, '') = :n",
                o=t.organization_id, w=t.id, m=int(canonical_material_id), u=uom, q=str(qty), n=note or "")
    if same is not None:
        return same["id"], False
    now = _now()
    db.session.execute(sa.text(
        "INSERT INTO material_requirements (organization_id, project_id, service_work_order_id, canonical_material_id, quantity, "
        "canonical_uom, status, source_kind, note, actor_display_name, created_at, updated_at) VALUES "
        "(:o, NULL, :w, :m, :q, :u, 'REVIEWED', 'MANUAL', :n, :a, :t, :t)"),
        {"o": t.organization_id, "w": t.id, "m": int(canonical_material_id), "q": str(qty), "u": uom, "n": note, "a": who, "t": now})
    db.session.commit()
    row = _one("SELECT id FROM material_requirements WHERE organization_id = :o AND service_work_order_id = :w ORDER BY id DESC", o=t.organization_id, w=t.id)
    return row["id"], True


# ---------------------------------------------------------------------------------------------------------- request
def request_quote(target: PurchasingTarget, *, user, requirement_ids, supplier_account_id: int) -> tuple[int, bool]:
    """Ask one supplier account to quote these requirements. Every requirement must be this service call's; asking again for the
    same requirements of the same supplier returns the open request instead of making a second."""
    t = _service_target(target)
    who = _member(user, t.organization_id, office=True)
    ids = sorted({int(i) for i in requirement_ids})
    if not ids:
        raise ServicePurchasingError("Choose at least one requirement.")
    reqs = _all("SELECT * FROM material_requirements WHERE organization_id = :o AND service_work_order_id = :w AND id IN (%s)"
                % ",".join(str(i) for i in ids), o=t.organization_id, w=t.id)
    if len(reqs) != len(ids):
        raise ServicePurchasingError("A requirement is not on this service call.")
    account = _one("SELECT * FROM contractor_supplier_accounts WHERE id = :i AND organization_id = :o", i=int(supplier_account_id), o=t.organization_id)
    if account is None:
        raise ServicePurchasingError("That supplier account was not found in this company.")
    ref = "R" + ",".join(str(i) for i in ids)
    ref = ref if len(ref) <= 40 else "R" + hashlib.sha256(ref.encode()).hexdigest()[:30]
    db.session.execute(sa.text("UPDATE service_work_orders SET id = id WHERE id = :i AND organization_id = :o"), {"i": t.id, "o": t.organization_id})
    open_ = _one("SELECT id FROM supplier_request_shares WHERE organization_id = :o AND service_work_order_id = :w AND supplier_id = :s "
                 "AND source_ref = :r AND status IN ('SENT', 'OPENED', 'RETURNED')", o=t.organization_id, w=t.id, s=account["supplier_id"], r=ref)
    if open_ is not None:
        return open_["id"], False
    shared = {"requirements": [{"number": n + 1, "requirement_id": r["id"], "canonical_material_id": r["canonical_material_id"],
                                "quantity": str(r["quantity"]), "unit": r["canonical_uom"]} for n, r in enumerate(reqs)]}
    db.session.execute(sa.text(
        "INSERT INTO supplier_request_shares (organization_id, project_id, service_work_order_id, supplier_id, contractor_supplier_account_id, "
        "number, request_kind, source_kind, source_ref, shared_json, status, sent_by_user_id, sent_by_name, sent_at) VALUES "
        "(:o, NULL, :w, :s, :a, :n, 'MATERIAL', 'SERVICE_REQUIREMENTS', :r, :j, 'SENT', :u, :b, :t)"),
        {"o": t.organization_id, "w": t.id, "s": account["supplier_id"], "a": account["id"], "n": _number("supplier_request_shares", t.organization_id, "SR"),
         "r": ref, "j": json.dumps(shared), "u": user.id, "b": who, "t": _now()})
    db.session.commit()
    return _one("SELECT id FROM supplier_request_shares WHERE organization_id = :o AND service_work_order_id = :w ORDER BY id DESC", o=t.organization_id, w=t.id)["id"], True


def return_quote(share_id: int, organization_id: str, *, prices: dict, quote_ref: str = "Q-1") -> None:
    """REHEARSAL STAND-IN for the supplier portal's quote (portal wiring is not part of this isolated adapter): the supplier
    prices each requested line. ``prices`` maps line number to a unit price."""
    _need()
    share = _claim("supplier_request_shares", int(share_id), organization_id)
    if share["service_work_order_id"] is None:
        raise ServicePurchasingError("This request is not for a service call.")
    if share["status"] not in ("SENT", "OPENED"):
        raise ServicePurchasingError("This request was already answered.")
    lines = []
    for r in json.loads(share["shared_json"])["requirements"]:
        price = Decimal(str(prices[r["number"]])).quantize(CENT)
        lines.append({"number": r["number"], "description": f"Material {r['canonical_material_id']}", "quantity": r["quantity"], "unit": r["unit"],
                      "net_unit_cost": str(price), "line_value": str((Decimal(r["quantity"]) * price).quantize(CENT))})
    total = sum((Decimal(l["line_value"]) for l in lines), Decimal("0"))
    db.session.execute(sa.text("UPDATE supplier_request_shares SET status = 'RETURNED', returned_at = :t, response_ref = :q, quote_json = :j WHERE id = :i"),
                       {"t": _now(), "q": quote_ref, "i": share["id"], "j": json.dumps({"lines": lines, "total_before_tax": str(total)})})
    db.session.commit()


def approve_quote(target: PurchasingTarget, *, user, share_id: int) -> None:
    """The office approves the returned quote. An order is refused until this has been done (the approval is kept, not skipped)."""
    t = _service_target(target)
    who = _member(user, t.organization_id, office=True)
    share = _claim("supplier_request_shares", int(share_id), t.organization_id)
    if share["service_work_order_id"] != t.id:
        raise ServicePurchasingError("That request is not on this service call.")
    quote = json.loads(share["quote_json"]) if share["quote_json"] else None
    if share["status"] != "RETURNED" or not quote:
        raise ServicePurchasingError("There is no returned quote to approve.")
    if quote.get("approved_at"):
        return
    quote["approved_by"], quote["approved_at"] = who, _now().isoformat(timespec="seconds")
    db.session.execute(sa.text("UPDATE supplier_request_shares SET quote_json = :j WHERE id = :i"), {"j": json.dumps(quote), "i": share["id"]})
    db.session.commit()


# --------------------------------------------------------------------------------------------------- purchase order
def place_order(target: PurchasingTarget, *, user, share_id: int, delivery_date: Optional[date] = None, site_contact: str = "") -> tuple[int, bool]:
    """The purchase order for an approved quote. One order per request: pressing it twice returns the first."""
    t = _service_target(target)
    who = _member(user, t.organization_id, office=True)
    share = _claim("supplier_request_shares", int(share_id), t.organization_id)
    if share["service_work_order_id"] != t.id:
        raise ServicePurchasingError("That request is not on this service call.")
    existing = _one("SELECT id FROM supplier_purchase_orders WHERE share_id = :s", s=share["id"])
    if existing is not None:
        return existing["id"], False
    quote = json.loads(share["quote_json"]) if share["quote_json"] else None
    if share["status"] != "RETURNED" or not quote or not quote.get("approved_at"):
        raise ServicePurchasingError("Approve the returned quote first.")
    from app.models.company_admin import ClientLocation
    from app.services.company_admin import address_line
    wo = _one("SELECT w.id, l.label, l.id AS site_id FROM service_work_orders w JOIN client_locations l ON l.id = w.location_id "
              "WHERE w.id = :i AND w.organization_id = :o", i=t.id, o=t.organization_id)
    address = ", ".join(x for x in (wo["label"], address_line(db.session.get(ClientLocation, wo["site_id"]))) if x)[:300]
    total = Decimal(quote["total_before_tax"]).quantize(CENT)
    db.session.execute(sa.text(
        "INSERT INTO supplier_purchase_orders (organization_id, project_id, service_work_order_id, share_id, supplier_id, number, quote_ref, "
        "lines_json, total, delivery_date, delivery_address, site_contact, status, placed_by_user_id, placed_by_name, placed_at) VALUES "
        "(:o, NULL, :w, :sh, :s, :n, :q, :l, :tot, :d, :a, :c, 'PLACED', :u, :b, :t)"),
        {"o": t.organization_id, "w": t.id, "sh": share["id"], "s": share["supplier_id"], "n": _number("supplier_purchase_orders", t.organization_id, "PO"),
         "q": share["response_ref"] or share["number"], "l": json.dumps(quote["lines"]), "tot": str(total), "d": delivery_date,
         "a": address or "Service call", "c": (site_contact or "").strip()[:160] or None, "u": user.id, "b": who, "t": _now()})
    db.session.commit()
    return _one("SELECT id FROM supplier_purchase_orders WHERE share_id = :s", s=share["id"])["id"], True


# ---------------------------------------------------------------------------------------------------------- delivery
def received_by_line(order_id: int) -> dict:
    totals: dict = {}
    for row in _all("SELECT lines_json FROM delivery_confirmations WHERE order_id = :i ORDER BY id", i=order_id):
        for line in json.loads(row["lines_json"]):
            good = max(Decimal(str(line.get("received") or "0")) - Decimal(str(line.get("damaged") or "0")), Decimal("0"))
            totals[int(line["number"])] = totals.get(int(line["number"]), Decimal("0")) + good
    return totals


def _whole_id(raw, what: str) -> int:
    """A record number typed or posted: digits only and a size the database holds. Anything else is refused, never a crash."""
    text = str(raw if raw is not None else "").strip()
    if not text.isascii() or not text.isdigit() or len(text) > 12 or int(text) < 1:
        raise ServicePurchasingError(f"{what} is not valid. Nothing was recorded.")
    return int(text)


def read_received(received, order_lines) -> dict:
    """What arrived, read strictly: every key must be a line of THIS order, written once; every quantity a plain number (up to three
    decimals). A repeated or conflicting line, an unknown line, a stray key or a bad number refuses the whole delivery."""
    from app.services.money_input import parse_decimal
    from app.services.service_work_orders import ServiceError

    if not isinstance(received, dict) or not received:
        raise ServicePurchasingError("Enter what arrived. Nothing was recorded.")
    wanted = {int(l["number"]) for l in order_lines}
    typed: dict = {}
    for key, raw in received.items():
        n = _whole_id(key, f"Line '{str(key)[:12]}'")
        if n not in wanted:
            raise ServicePurchasingError(f"Line {n} is not on this order. Nothing was recorded.")
        if n in typed:
            raise ServicePurchasingError(f"Line {n} was sent more than once. Nothing was recorded.")
        try:
            typed[n] = parse_decimal(raw if str(raw).strip() != "" else "0", f"Line {n}", places=3, allow_zero=True, maximum=Decimal("1000000"))
        except ServiceError as exc:
            raise ServicePurchasingError(str(exc)) from exc
    for n in wanted:
        typed.setdefault(n, Decimal("0"))
    return typed


@guarded
def confirm_delivery(target: PurchasingTarget, *, user, order_id: int, received: dict, client_uuid: str, note: str = "") -> tuple[int, bool]:
    """What arrived (any crew member of the company). The same client_uuid with the same order, quantities and note returns the first
    confirmation (an exact retry). The same id for another call or order, other quantities or another note is a conflict and is refused:
    it never returns the old confirmation as if it were the new one, and an id is never shortened to match an old one. Input that
    names a line twice, names a line the order does not have, or is not a number is refused whole. Never more than is still outstanding.
    Fully received closes the order; short leaves it open."""
    t = _service_target(target)
    who = _member(user, t.organization_id, office=False)
    uuid = (client_uuid or "").strip()
    if not uuid:
        raise ServicePurchasingError("This confirmation needs its own id so a retry is safe. Nothing was recorded.")
    if len(uuid) > 36 or not uuid.isascii() or not all(ch.isalnum() or ch in "-_" for ch in uuid):
        raise ServicePurchasingError("This confirmation id is not valid (letters, digits and dashes, at most 36). Nothing was recorded.")
    order_id = _whole_id(order_id, "That order")
    order = _claim("supplier_purchase_orders", order_id, t.organization_id)     # under the order's claim, so a retry cannot race
    order_lines = json.loads(order["lines_json"])
    typed = read_received(received, order_lines)
    clean_note = (note or "").strip()[:300] or None
    again = _one("SELECT id, order_id, service_work_order_id, lines_json, note FROM delivery_confirmations WHERE organization_id = :o AND client_uuid = :u",
                 o=t.organization_id, u=uuid)
    if again is not None:
        same = (again["order_id"] == order["id"] and again["service_work_order_id"] == t.id and (again["note"] or None) == clean_note and
                {int(l["number"]): Decimal(str(l["received"])) for l in json.loads(again["lines_json"])} == typed)
        if not same:
            raise ServicePurchasingError("This confirmation id was already used for a different delivery. Nothing was recorded. "
                                         "Make a new confirmation for what arrived.")
        return again["id"], False
    if order["service_work_order_id"] != t.id:
        raise ServicePurchasingError("That order is not on this service call.")
    if order["status"] not in OPEN_PO:
        raise ServicePurchasingError("This order is already closed (delivered or cancelled).")
    already = received_by_line(order["id"])
    lines, short = [], False
    for line in order_lines:
        n = int(line["number"])
        got = typed[n]
        left = Decimal(str(line["quantity"])) - already.get(n, Decimal("0"))
        if got > left:
            raise ServicePurchasingError(f"Line {n}: only {left} is still to come.")
        short = short or (left - got) > 0
        lines.append({"number": n, "ordered": str(line["quantity"]), "received": str(got), "damaged": "0"})
    if all(Decimal(l["received"]) == 0 for l in lines):
        raise ServicePurchasingError("Enter what arrived.")
    db.session.execute(sa.text(
        "INSERT INTO delivery_confirmations (organization_id, project_id, service_work_order_id, order_id, client_uuid, outcome, lines_json, note, "
        "confirmed_by_user_id, confirmed_by_name, confirmed_at, exception_status) VALUES "
        "(:o, NULL, :w, :ord, :u, :out, :l, :n, :uid, :b, :t, :ex)"),
        {"o": t.organization_id, "w": t.id, "ord": order["id"], "u": uuid, "out": "SHORT" if short else "RECEIVED", "l": json.dumps(lines),
         "n": clean_note, "uid": user.id, "b": who, "t": _now(), "ex": "OPEN" if short else "NONE"})
    if not short:
        db.session.execute(sa.text("UPDATE supplier_purchase_orders SET status = 'DELIVERED' WHERE id = :i"), {"i": order["id"]})
    db.session.commit()
    return _one("SELECT id FROM delivery_confirmations WHERE organization_id = :o AND client_uuid = :u", o=t.organization_id, u=uuid)["id"], True


def delivery_value(lines_json, prices: dict) -> Decimal:
    """The exact (unrounded) value of what one delivery brought: good quantity times the ordered price, line by line."""
    total = Decimal("0")
    for line in json.loads(lines_json):
        good = max(Decimal(str(line["received"])) - Decimal(str(line.get("damaged") or "0")), Decimal("0"))
        total += good * prices[int(line["number"])]
    return total


def _cents(value: Decimal) -> Decimal:
    from decimal import ROUND_HALF_UP
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def delivery_amount(order_id: int, confirmation_id: int) -> Decimal:
    """What one delivery posts to cost. It is the order's running value rounded to the cent after this delivery, less the same
    rounded after the deliveries before it (in the order they were confirmed), so any set of partial deliveries adds up to the cent
    to the whole, whatever order they are posted in and however often a posting is retried. Two half receipts of a $12.01 unit post
    $6.01 and $6.00; of a $12.03 unit, $6.02 and $6.01."""
    order = _one("SELECT lines_json FROM supplier_purchase_orders WHERE id = :i", i=order_id)
    prices = {int(l["number"]): Decimal(str(l["net_unit_cost"])) for l in json.loads(order["lines_json"])}
    before, through = Decimal("0"), Decimal("0")
    for row in _all("SELECT id, lines_json FROM delivery_confirmations WHERE order_id = :o AND id <= :c ORDER BY id", o=order_id, c=confirmation_id):
        value = delivery_value(row["lines_json"], prices)
        if row["id"] < confirmation_id:
            before += value
        through += value
    return _cents(through) - _cents(before)


@guarded
def post_received_cost(target: PurchasingTarget, *, user, confirmation_id: int) -> tuple[int, bool]:
    """Post what one delivery brought, at the ordered price, before tax, as material cost on the service call. Once per delivery:
    posting it again returns the first posting, so a partial receipt can never be counted twice."""
    t = _service_target(target)
    who = _member(user, t.organization_id, office=True)
    conf = _claim("delivery_confirmations", _whole_id(confirmation_id, "That delivery"), t.organization_id)
    if conf["service_work_order_id"] != t.id:
        raise ServicePurchasingError("That delivery is not on this service call.")
    posted = _one("SELECT id FROM project_direct_cost_actuals WHERE delivery_confirmation_id = :c", c=conf["id"])
    if posted is not None:
        return posted["id"], False
    order = _one("SELECT * FROM supplier_purchase_orders WHERE id = :i", i=conf["order_id"])
    amount = delivery_amount(order["id"], conf["id"])
    db.session.execute(sa.text(
        "INSERT INTO project_direct_cost_actuals (organization_id, project_id, service_work_order_id, user_id, actor_display_name, cost_class, amount, "
        "incurred_on, note, source, created_at, purchase_order_id, delivery_confirmation_id) VALUES "
        "(:o, NULL, :w, :u, :a, 'material', :amt, :d, :n, 'DELIVERY_CONFIRMATION', :t, :po, :c)"),
        {"o": t.organization_id, "w": t.id, "u": user.id, "a": who, "amt": str(amount), "d": _now().date(), "n": f"Received on {order['number']}",
         "t": _now(), "po": order["id"], "c": conf["id"]})
    db.session.commit()
    return _one("SELECT id FROM project_direct_cost_actuals WHERE delivery_confirmation_id = :c", c=conf["id"])["id"], True


def commitment_summary(target: PurchasingTarget) -> dict:
    """Committed (every order not cancelled), posted (what arrived, once each) and the open commitment between them."""
    t = _service_target(target)
    committed = sum((Decimal(str(r["total"])) for r in _all(
        "SELECT total FROM supplier_purchase_orders WHERE organization_id = :o AND service_work_order_id = :w AND status != 'CANCELLED'",
        o=t.organization_id, w=t.id)), Decimal("0")).quantize(CENT)
    posted = sum((Decimal(str(r["amount"])) for r in _all(
        "SELECT amount FROM project_direct_cost_actuals WHERE organization_id = :o AND service_work_order_id = :w AND cost_class = 'material'",
        o=t.organization_id, w=t.id)), Decimal("0")).quantize(CENT)
    return {"committed": committed, "posted": posted, "open_commitment": max(committed - posted, Decimal("0")).quantize(CENT)}
