"""Business logic for Change Orders."""

import re
from datetime import date, datetime
from app.services.local_time import local_today
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

from app import db
from app.project_controls import repository as repo
from app.project_controls.models import (
    CHANGE_ORDER_STATUSES,
    ChangeOrder,
    ChangeOrderItem,
)
from app.services.organization_records import (
    acting_organization_id,
    require_organization_change_order,
    require_organization_change_order_item,
    require_organization_estimate_version,
    require_organization_project,
)
from app.models.work_structure import SCOPE_AUTHORIZING_CHANGE_ORDER_STATUSES
from app.services.project_operating_lifecycle import (
    project_is_closed,
    raise_if_project_closed,
)
from app.services.work_scope import change_order_is_extra_work
from app.presentation.contractor_copy import PROJECT_CLOSED_NEW_WORK

MONEY = Decimal("0.01")
HUNDRED = Decimal("100")


class ChangeOrderServiceError(Exception):
    pass


CHANGE_ORDER_CANNOT_MOVE = "That change order cannot be moved to another project."
APPROVED_INTERNAL_DIRECT_COST_UNSET = object()
APPROVED_INTERNAL_COST_FROZEN = (
    "Approved internal direct cost cannot be changed while this change order is approved."
)
APPROVED_INTERNAL_COST_REQUIRED = (
    "Confirm the approved internal direct cost for this extra work."
)
APPROVED_INTERNAL_COST_NEGATIVE = "Approved internal direct cost cannot be negative."


ADMINISTRATIVE_CO_FIELDS = frozenset({"status", "notes"})


def as_decimal(value, default="0"):
    if value is None or value == "":
        value = default
    try:
        out = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ChangeOrderServiceError("Enter a valid number.") from exc
    return _finite(out)


def _finite(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ChangeOrderServiceError("Enter a valid number.")
    return value


def typed_number(raw, label, *, places=2, minimum=Decimal("0"), maximum=None, allow_zero=True, allow_negative=False):
    """A number a person typed on a change-order screen: read one way only, never guessed. NaN, exponents ("1e3"), more decimal
    places than the field keeps ("1.005"), a decimal comma and anything beyond the stored size are refused and nothing is saved."""
    from app.services.money_input import parse_decimal
    from app.services.service_work_orders import ServiceError

    try:
        return parse_decimal(raw, label, places=places, minimum=minimum, maximum=maximum, allow_zero=allow_zero,
                             allow_negative=allow_negative, currency=True)
    except ServiceError as exc:
        raise ChangeOrderServiceError(str(exc)) from exc


def line_quantity(raw):
    return typed_number(raw, "Quantity", places=3)


def line_price(raw):
    """A line's unit price (a credit is a negative price: the screens sign it from the Charge/Credit choice)."""
    return typed_number(raw, "Unit price", places=2, minimum=None, allow_negative=True)


def signed_line_price(raw, entry_type):
    amount = line_price(raw if raw not in (None, "") else "0")
    return -abs(amount) if (entry_type or "").strip().lower() == "credit" else amount


def percent_input(raw, label, *, maximum):
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return Decimal("0")
    if not isinstance(raw, str):
        raw = str(raw)
    return typed_number(raw, label, places=3, maximum=maximum)


def _fit_total(value, what):
    from app.services.money_input import fit
    from app.services.service_work_orders import ServiceError

    try:
        return fit(value, what)
    except ServiceError as exc:
        raise ChangeOrderServiceError(str(exc)) from exc


def is_billed(change_order) -> bool:
    """True once the change order is invoiced (status, or a live customer invoice raised from it)."""
    if change_order.status == "Invoiced":
        return True
    from app.models.accounting import INVOICE_VOID, CustomerInvoice

    return db.session.query(CustomerInvoice.id).filter(
        CustomerInvoice.change_order_id == change_order.id, CustomerInvoice.status != INVOICE_VOID).first() is not None


def terms_lock(change_order):
    """Why this change order's terms (lines, markup, HST, title, description, reason) cannot change, or None when they can. Billed,
    approved and sent terms are protected here, on the server, whatever form or stale page asked. The way to correct them is the
    existing one: while it is not billed or sent, set the status back to Draft or Pending Approval, correct it and approve again."""
    from app.services.change_order_review import is_change_order_sent

    if is_billed(change_order):
        return "This change order has been invoiced, so its terms cannot change. Void the invoice first if it was raised in error. Nothing was recorded."
    if is_change_order_sent(change_order.id, change_order.organization_id):
        return "This change order has been sent to the customer, so its terms cannot change. Nothing was recorded."
    if change_order.status == "Approved":
        return ("This change order is approved, so its terms cannot change. To correct them, set the status back to Draft, make the "
                "change and approve it again. Nothing was recorded.")
    return None


STALE_CHANGE_ORDER = ("This change order was changed (its terms, lines or status) after you opened this page, so nothing was saved. "
                      "Reload the change order, check what it says now, and make your change again on purpose.")


def change_order_revision(change_order) -> str:
    """What a change-order page showed: its status, terms and every line. A form carries this and every write checks it, under the
    company claim, so a page served before another tab changed the terms, the lines or the status cannot write over them."""
    import hashlib

    items = sorted(change_order.items or [], key=lambda i: i.id)
    lines = "|".join(f"{i.id}:{i.description}:{i.quantity}:{i.unit}:{i.unit_price}:{getattr(i, 'cost_kind', '')}" for i in items)
    head = "|".join(str(getattr(change_order, name, "")) for name in (
        "status", "updated_at", "approved_date", "title", "description", "reason", "notes", "markup_percent", "tax_percent", "estimate_version_id",
        "approved_internal_direct_cost"))
    return hashlib.sha256(f"co|{change_order.id}|{head}|{lines}".encode()).hexdigest()[:32]


def check_revision(change_order, seen) -> None:
    """Refuse a write made from a page that is not the change order as it is now. A caller that has no page (a test or an import)
    passes nothing and is not judged; the Office screens always pass it."""
    if seen is None:
        return
    db.session.refresh(change_order)
    if str(seen) != change_order_revision(change_order):
        raise ChangeOrderServiceError(STALE_CHANGE_ORDER)


def _sent(change_order) -> bool:
    from app.services.change_order_review import is_change_order_sent

    return is_change_order_sent(change_order.id, change_order.organization_id)


def _require_open_terms(change_order):
    reason = terms_lock(change_order)
    if reason is not None:
        raise ChangeOrderServiceError(reason)


def _claim_once(org):
    """Take the company claim (shared with every money action) unless this transaction already holds it. Returns True when taken here."""
    from app.services.company_claim import claim_company

    tx = db.session().get_transaction()
    if tx is not None and db.session.info.get("co_claim") is tx:
        return False
    claim_company(org)
    db.session.info["co_claim"] = db.session().get_transaction()
    return True


def claimed(owner_of):
    """Run a change-order action under the company claim, so approve, edit and invoice cannot interleave; any refusal rolls back."""
    import functools

    def wrap(fn):
        @functools.wraps(fn)
        def run(first, *args, **kwargs):
            org = owner_of(first, kwargs)
            taken = _claim_once(org)
            try:
                return fn(first, *args, **kwargs)
            except BaseException:
                if taken:
                    db.session.rollback()
                raise
        return run
    return wrap


def _org_of_order(change_order, kwargs):
    return change_order.organization_id


def _org_of_item(item, kwargs):
    return item.change_order.organization_id


def as_money(value):
    return as_decimal(value).quantize(MONEY, rounding=ROUND_HALF_UP)


def parse_approved_internal_direct_cost(raw):
    """Blank → NULL. 0.00 is a captured estimate. Negative fails."""
    if raw is APPROVED_INTERNAL_DIRECT_COST_UNSET:
        return APPROVED_INTERNAL_DIRECT_COST_UNSET
    if raw is None:
        return None
    if isinstance(raw, str) and not str(raw).strip():
        return None
    amount = typed_number(raw, "Direct cost", minimum=None, allow_negative=True)
    if amount < 0:
        raise ChangeOrderServiceError(APPROVED_INTERNAL_COST_NEGATIVE)
    return amount


def form_approved_internal_direct_cost(form):
    if "approved_internal_direct_cost" not in form:
        return APPROVED_INTERNAL_DIRECT_COST_UNSET
    return form.get("approved_internal_direct_cost")


def _status_is_authorizing(status) -> bool:
    return status in SCOPE_AUTHORIZING_CHANGE_ORDER_STATUSES


def _cost_kind(value):
    """A change-order item's cost type (ruling 4, 2 Nov 2026); blank is unclassified."""
    from app.services.pricing_engine import COST_KINDS

    text = (value or "").strip().lower()
    if not text:
        return None
    if text not in COST_KINDS:
        raise ChangeOrderServiceError("Choose the kind of cost for the line (or leave it unclassified).")
    return text


def _kind_of_estimate_line(line):
    """The cost type of an estimate line copied into a change order: the engine's own bucket for it."""
    from app.services.pricing_engine import BUCKET_UNCLASSIFIED, pricing_bucket

    bucket = pricing_bucket(line)
    return None if bucket == BUCKET_UNCLASSIFIED else bucket


def apply_item_calculations(item):
    quantity = as_decimal(item.quantity)
    unit_price = as_decimal(item.unit_price)
    item.quantity = quantity
    item.unit_price = unit_price
    item.total = _fit_total(as_money(quantity * unit_price), "That line")
    return item


def recalculate_change_order(change_order):
    subtotal = Decimal("0")
    for item in change_order.items:
        apply_item_calculations(item)
        subtotal += _fit_total(as_money(item.total), "That line")

    change_order.subtotal = _fit_total(as_money(subtotal), "That subtotal")
    if change_order.pricing_snapshot_id:
        from app.services.pricing_engine import (
            PricingEngineError,
            price_change_order_from_snapshot,
        )

        try:
            price_change_order_from_snapshot(change_order)
        except PricingEngineError as exc:
            raise ChangeOrderServiceError(str(exc)) from exc
        change_order.updated_at = datetime.utcnow()
        return change_order

    markup_percent = as_decimal(change_order.markup_percent or 0)
    tax_percent = as_decimal(change_order.tax_percent or 0)
    if markup_percent < 0 or tax_percent < 0:
        raise ChangeOrderServiceError("Percents cannot be negative.")

    change_order.markup_percent = markup_percent
    change_order.tax_percent = tax_percent
    change_order.markup = as_money(change_order.subtotal * markup_percent / HUNDRED)
    taxable = change_order.subtotal + change_order.markup
    change_order.tax = as_money(taxable * tax_percent / HUNDRED)
    change_order.markup = _fit_total(change_order.markup, "That markup")
    change_order.tax = _fit_total(change_order.tax, "That tax")
    change_order.total = _fit_total(as_money(taxable + change_order.tax), "That total")
    change_order.updated_at = datetime.utcnow()
    return change_order


_TAX_PERCENT_IN_TEXT = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def _version_tax_percent(version):
    """The tax rate the version's proposal would quote (pricing snapshot first, as the proposal does)."""
    from app.services.estimate_output import named_method_governs

    pricing = getattr(version, "pricing_snapshot", None)
    if named_method_governs(pricing) and pricing.tax_percent is not None:
        return Decimal(pricing.tax_percent)
    if version.tax_percent is not None:
        return Decimal(version.tax_percent)
    return None


def project_default_tax_percent(project):
    """The project's established tax rate for a new change order (Joel, 21 Oct 2026: never silently 0 %).

    1. The project's accepted proposal (newest), as quoted to the customer.
    2. Else the current version of the project's newest estimate, when it carries a rate.
    3. Else the organization's tax jurisdiction setting (for example "Ontario (HST 13%)").
    The office can still change it on the change order.
    """
    from app.models.estimate import Estimate
    from app.models.organization import Organization
    from app.models.proposal import Proposal

    if project is None:
        return Decimal("0")
    accepted = (
        Proposal.query.join(Estimate, Proposal.estimate_id == Estimate.id)
        .filter(Estimate.project_id == project.id, Proposal.status == "Accepted")
        .order_by(Proposal.id.desc())
        .first()
    )
    if accepted is not None and accepted.tax_percent is not None:
        return as_decimal(accepted.tax_percent)
    estimates = (
        Estimate.query.filter_by(project_id=project.id).order_by(Estimate.id.desc()).all()
    )
    for estimate in estimates:
        version = estimate.current_version
        if version is None:
            continue
        rate = _version_tax_percent(version)
        if rate is not None and rate > 0:
            return rate
    org = db.session.get(Organization, project.organization_id)
    match = _TAX_PERCENT_IN_TEXT.search(getattr(org, "tax_jurisdiction", None) or "")
    if match:
        return Decimal(match.group(1))
    return Decimal("0")


def create_change_order(
    *,
    project,
    title,
    description=None,
    reason=None,
    requested_by=None,
    requested_date=None,
    estimate_version=None,
    markup_percent=0,
    tax_percent=None,
    notes=None,
    copy_estimate_lines=False,
    number=None,
    status="Draft",
    organization_id=None,
    commit=True,
):
    title = (title or "").strip()
    if not title:
        raise ChangeOrderServiceError("Title is required.")
    if project is None:
        raise ChangeOrderServiceError("Project is required.")
    org_id = acting_organization_id(organization_id)
    project = require_organization_project(
        project,
        organization_id=org_id,
        error_class=ChangeOrderServiceError,
        message="Project not found.",
    )
    from app.services.time_entry import raise_if_company_time

    raise_if_company_time(project, ChangeOrderServiceError)  # Shop / Company Work is not a customer job
    raise_if_project_closed(project, ChangeOrderServiceError)
    if status not in CHANGE_ORDER_STATUSES:
        raise ChangeOrderServiceError("Select a valid status.")

    if estimate_version is not None:
        estimate_version = require_organization_estimate_version(
            estimate_version,
            organization_id=org_id,
            error_class=ChangeOrderServiceError,
            message="Not found.",
        )
        estimate = estimate_version.estimate
        if estimate.project_id != project.id:
            raise ChangeOrderServiceError(
                "Estimate version does not belong to this project."
            )

    change_order = ChangeOrder(
        organization_id=project.organization_id,
        project_id=project.id,
        estimate_version_id=estimate_version.id if estimate_version else None,
        number=number
        or repo.next_change_order_number(organization_id=project.organization_id),
        title=title,
        description=(description or "").strip() or None,
        reason=(reason or "").strip() or None,
        status=status,
        requested_by=(requested_by or "").strip() or None,
        requested_date=requested_date or local_today(),
        approved_date=local_today() if status == "Approved" else None,
        markup_percent=percent_input(markup_percent, "Markup %", maximum=Decimal("1000")) if isinstance(markup_percent, str) else as_decimal(markup_percent),
        tax_percent=(
            project_default_tax_percent(project)
            if tax_percent is None or (isinstance(tax_percent, str) and not tax_percent.strip())
            else (percent_input(tax_percent, "Tax %", maximum=Decimal("100")) if isinstance(tax_percent, str) else as_decimal(tax_percent))
        ),
        notes=(notes or "").strip() or None,
    )
    repo.add_change_order(change_order)
    db.session.flush()

    if estimate_version is not None:
        from app.services.pricing_engine import (
            PricingEngineError,
            inherit_snapshot_for_change_order,
        )

        try:
            inherit_snapshot_for_change_order(
                change_order, estimate_version, actor=requested_by
            )
        except PricingEngineError as exc:
            raise ChangeOrderServiceError(str(exc)) from exc

    if copy_estimate_lines and estimate_version is not None:
        use_direct_cost = change_order.pricing_snapshot_id is not None
        sort_order = 0
        from app.services.work_packages import section_participates

        for section in estimate_version.sections:
            if not section_participates(section):
                continue  # work excluded from Brayman's price is not carried into a change order (30 Oct 2026)
            for line in section.line_items:
                quantity = as_decimal(line.quantity)
                if use_direct_cost:
                    if quantity == 0:
                        unit_price = as_decimal(line.extended_cost)
                    else:
                        unit_price = as_decimal(line.extended_cost) / quantity
                elif quantity == 0:
                    unit_price = as_decimal(line.sell_price)
                else:
                    unit_price = as_decimal(line.sell_price) / quantity
                item = ChangeOrderItem(
                    change_order_id=change_order.id,
                    description=line.description,
                    quantity=quantity,
                    unit=line.unit,
                    unit_price=unit_price,
                    sort_order=sort_order,
                    cost_kind=_kind_of_estimate_line(line),
                )
                apply_item_calculations(item)
                change_order.items.append(item)
                sort_order += 1

    recalculate_change_order(change_order)
    if commit:
        db.session.commit()
    else:
        db.session.flush()
    return change_order


@claimed(_org_of_order)
def update_change_order(change_order, **fields):
    seen_revision = fields.pop("seen_revision", None)
    organization_id = fields.pop("organization_id", None)
    org_id = acting_organization_id(organization_id)
    change_order = require_organization_change_order(
        change_order,
        organization_id=org_id,
        error_class=ChangeOrderServiceError,
        message="Not found.",
    )
    check_revision(change_order, seen_revision)
    _refuse_changed_terms(change_order, fields)
    if project_is_closed(change_order.project):
        extra = set(fields) - ADMINISTRATIVE_CO_FIELDS
        if extra:
            raise ChangeOrderServiceError(PROJECT_CLOSED_NEW_WORK)
    if "project_id" in fields and fields["project_id"]:
        posted_id = int(fields["project_id"])
        if posted_id != change_order.project_id:
            raise ChangeOrderServiceError(CHANGE_ORDER_CANNOT_MOVE)
    if "title" in fields:
        title = (fields["title"] or "").strip()
        if not title:
            raise ChangeOrderServiceError("Title is required.")
        change_order.title = title

    for field in ("description", "reason", "requested_by", "notes"):
        if field in fields:
            value = (fields.get(field) or "").strip() or None
            setattr(change_order, field, value)

    if "requested_date" in fields:
        change_order.requested_date = fields["requested_date"]

    if "estimate_version_id" in fields:
        version_id = fields["estimate_version_id"] or None
        if version_id:
            version = require_organization_estimate_version(
                version_id,
                organization_id=org_id,
                error_class=ChangeOrderServiceError,
                message="Not found.",
            )
            if version.estimate.project_id != change_order.project_id:
                raise ChangeOrderServiceError(
                    "Estimate version does not belong to this project."
                )
            change_order.estimate_version_id = version.id
        else:
            change_order.estimate_version_id = None

    if "markup_percent" in fields:
        change_order.markup_percent = _percent_field(fields["markup_percent"], "Markup %", Decimal("1000"))
    if "tax_percent" in fields:
        change_order.tax_percent = _percent_field(fields["tax_percent"], "Tax %", Decimal("100"))

    if (
        "approved_internal_direct_cost" in fields
        and fields["approved_internal_direct_cost"]
        is not APPROVED_INTERNAL_DIRECT_COST_UNSET
        and _status_is_authorizing(change_order.status)
    ):
        raise ChangeOrderServiceError(APPROVED_INTERNAL_COST_FROZEN)

    if "status" in fields:
        _change_status(
            change_order,
            fields["status"],
            commit=False,
            organization_id=org_id,
            approved_internal_direct_cost=fields.get(
                "approved_internal_direct_cost",
                APPROVED_INTERNAL_DIRECT_COST_UNSET,
            ),
        )

    recalculate_change_order(change_order)
    db.session.commit()
    return change_order


def _percent_field(raw, label, maximum):
    return percent_input(raw, label, maximum=maximum) if isinstance(raw, str) else _finite(as_decimal(raw))


def _refuse_changed_terms(change_order, fields):
    """On a locked change order a header post may only repeat the terms it already has (the edit form always posts them all);
    changing any of them is refused before anything is touched."""
    reason = terms_lock(change_order)
    if reason is None:
        return
    changed = []
    for name in ("title", "description", "reason"):
        if name in fields and (fields[name] or "").strip() != (getattr(change_order, name) or ""):
            changed.append(name)
    for name, label, top in (("markup_percent", "Markup %", Decimal("1000")), ("tax_percent", "Tax %", Decimal("100"))):
        if name in fields and _percent_field(fields[name], label, top) != as_decimal(getattr(change_order, name) or 0):
            changed.append(name)
    if "estimate_version_id" in fields and (int(fields["estimate_version_id"] or 0) or None) != change_order.estimate_version_id:
        changed.append("estimate_version_id")
    if changed:
        raise ChangeOrderServiceError(reason)


@claimed(_org_of_order)
def update_change_order_status(change_order, status, *, commit=True, organization_id=None,
                               approved_internal_direct_cost=APPROVED_INTERNAL_DIRECT_COST_UNSET, seen_revision=None):
    check_revision(change_order, seen_revision)
    return _change_status(change_order, status, commit=commit, organization_id=organization_id,
                          approved_internal_direct_cost=approved_internal_direct_cost)


def _change_status(
    change_order,
    status,
    *,
    commit=True,
    organization_id=None,
    approved_internal_direct_cost=APPROVED_INTERNAL_DIRECT_COST_UNSET,
):
    change_order = require_organization_change_order(
        change_order,
        organization_id=acting_organization_id(organization_id),
        error_class=ChangeOrderServiceError,
        message="Not found.",
    )
    if status not in CHANGE_ORDER_STATUSES:
        raise ChangeOrderServiceError("Select a valid status.")
    previous = change_order.status
    if (status != previous and previous in ("Approved", "Invoiced") and status not in ("Approved", "Invoiced")
            and (is_billed(change_order) or _sent(change_order))):
        # the existing reopen-and-reapprove flow is for terms nobody has been billed or sent: a billed or sent change order
        # is not reset to Draft (or rejected or cancelled) by a status post
        raise ChangeOrderServiceError(terms_lock(change_order) or "This change order cannot be reopened. Nothing was recorded.")
    entering_approved = status == "Approved" and previous != "Approved"
    is_extra = change_order_is_extra_work(
        change_order, organization_id=change_order.organization_id
    )

    parsed_cost = parse_approved_internal_direct_cost(approved_internal_direct_cost)
    if (
        _status_is_authorizing(previous)
        and parsed_cost is not APPROVED_INTERNAL_DIRECT_COST_UNSET
        and not entering_approved
    ):
        raise ChangeOrderServiceError(APPROVED_INTERNAL_COST_FROZEN)
    if is_extra and entering_approved:
        if parsed_cost is APPROVED_INTERNAL_DIRECT_COST_UNSET:
            raise ChangeOrderServiceError(APPROVED_INTERNAL_COST_REQUIRED)
        change_order.approved_internal_direct_cost = parsed_cost

    change_order.status = status
    if entering_approved:
        change_order.approved_date = local_today()
    if status != "Approved" and previous == "Approved" and status in (
        "Draft",
        "Pending Approval",
        "Rejected",
        "Cancelled",
    ):
        change_order.approved_date = None
    change_order.updated_at = datetime.utcnow()
    if commit:
        db.session.commit()
    return change_order


def capture_approved_internal_direct_cost_on_late_extra_link(
    change_order,
    *,
    was_extra_work: bool,
    approved_internal_direct_cost=APPROVED_INTERNAL_DIRECT_COST_UNSET,
    organization_id=None,
):
    """Capture on Extra→already-authorizing CO. Freeze if already Extra Work."""
    change_order = require_organization_change_order(
        change_order,
        organization_id=acting_organization_id(organization_id),
        error_class=ChangeOrderServiceError,
        message="Not found.",
    )
    if not _status_is_authorizing(change_order.status):
        return change_order
    parsed_cost = parse_approved_internal_direct_cost(approved_internal_direct_cost)
    if was_extra_work:
        if (
            parsed_cost is not APPROVED_INTERNAL_DIRECT_COST_UNSET
            and parsed_cost is not None
        ):
            raise ChangeOrderServiceError(APPROVED_INTERNAL_COST_FROZEN)
        return change_order
    if parsed_cost is APPROVED_INTERNAL_DIRECT_COST_UNSET:
        parsed_cost = None
    change_order.approved_internal_direct_cost = parsed_cost
    if change_order.status == "Approved" and change_order.approved_date is None:
        change_order.approved_date = local_today()
    change_order.updated_at = datetime.utcnow()
    return change_order


@claimed(_org_of_order)
def add_change_order_item(
    change_order,
    *,
    description,
    quantity=1,
    unit="ea",
    unit_price=0,
    organization_id=None,
    guided_stage_id=None,
    cost_kind=None,
    seen_revision=None,
):
    change_order = require_organization_change_order(
        change_order,
        organization_id=acting_organization_id(organization_id),
        error_class=ChangeOrderServiceError,
        message="Not found.",
    )
    check_revision(change_order, seen_revision)
    raise_if_project_closed(change_order.project, ChangeOrderServiceError)
    _require_open_terms(change_order)
    package_id = None
    if guided_stage_id:
        from app.models.guided_estimating import GuidedEstimateStage

        stage = db.session.get(GuidedEstimateStage, int(guided_stage_id))
        if (stage is None or stage.organization_id != change_order.organization_id
                or stage.guided_estimate.project_id != change_order.project_id):
            raise ChangeOrderServiceError("That work package is not on this project.")
        package_id = stage.id
    description = (description or "").strip()
    unit = (unit or "").strip()
    if not description:
        raise ChangeOrderServiceError("Description is required.")
    if not unit:
        raise ChangeOrderServiceError("Unit is required.")

    sort_order = 0
    if change_order.items:
        sort_order = max(item.sort_order for item in change_order.items) + 1

    item = ChangeOrderItem(
        change_order_id=change_order.id,
        description=description,
        quantity=line_quantity(quantity),
        unit=unit,
        unit_price=line_price(unit_price),
        sort_order=sort_order,
        guided_stage_id=package_id,
        cost_kind=_cost_kind(cost_kind),
    )
    apply_item_calculations(item)
    change_order.items.append(item)
    recalculate_change_order(change_order)
    db.session.commit()
    return item


@claimed(_org_of_item)
def update_change_order_item(
    item,
    *,
    description=None,
    quantity=None,
    unit=None,
    unit_price=None,
    organization_id=None,
    cost_kind=Ellipsis,
    seen_revision=None,
):
    org_id = acting_organization_id(organization_id)
    item = require_organization_change_order_item(
        item,
        organization_id=org_id,
        error_class=ChangeOrderServiceError,
        message="Not found.",
    )
    check_revision(item.change_order, seen_revision)
    raise_if_project_closed(item.change_order.project, ChangeOrderServiceError)
    _require_open_terms(item.change_order)
    if description is not None:
        description = description.strip()
        if not description:
            raise ChangeOrderServiceError("Description is required.")
        item.description = description
    if unit is not None:
        unit = unit.strip()
        if not unit:
            raise ChangeOrderServiceError("Unit is required.")
        item.unit = unit
    if quantity is not None:
        item.quantity = line_quantity(quantity)
    if unit_price is not None:
        item.unit_price = line_price(unit_price)
    if cost_kind is not Ellipsis:
        item.cost_kind = _cost_kind(cost_kind)

    apply_item_calculations(item)
    recalculate_change_order(item.change_order)
    db.session.commit()
    return item


@claimed(_org_of_item)
def delete_change_order_item(item, *, organization_id=None, seen_revision=None):
    org_id = acting_organization_id(organization_id)
    item = require_organization_change_order_item(
        item,
        organization_id=org_id,
        error_class=ChangeOrderServiceError,
        message="Not found.",
    )
    change_order = item.change_order
    check_revision(change_order, seen_revision)
    raise_if_project_closed(change_order.project, ChangeOrderServiceError)
    _require_open_terms(change_order)
    change_order_id = change_order.id
    repo.delete_change_order_item(item)
    db.session.flush()
    db.session.expire(change_order, ["items"])
    change_order = repo.get_change_order(change_order_id, organization_id=org_id)
    recalculate_change_order(change_order)
    db.session.commit()
    return change_order
