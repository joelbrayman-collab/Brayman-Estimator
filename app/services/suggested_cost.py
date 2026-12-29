"""Suggested cost on an estimate line from a returned quote. A person confirms; nothing changes before.

Labour: the selected subcontract quote (evidence only) suggests a unit cost of quote amount / line
quantity. Confirming sets the line's working unit cost and records who, when and the prior unit cost
in the line's own override provenance. Reverting restores the prior unit cost. No table is added.

Materials: the latest APPROVED contractor cost for the line's canonical material suggests the unit
cost. Confirming uses the existing consume_approved_contractor_cost (approval, unit and currency
checks and the costing freeze are unchanged).
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from app import db
from app.models.contractor_cost_approval import (
    CONTRACTOR_COST_APPROVAL_APPROVED,
    ContractorCostApproval,
)
from app.models.estimate import EstimateLineItem
from app.services.estimate_builder import apply_line_item_calculations
from app.services.estimate_costing import (
    EstimateCostingError,
    assert_human_costing_actor,
    consume_approved_contractor_cost,
    version_is_costing_editable,
)
from app.services.subcontract_quote import selected_quote_for_line

SOURCE_LABOUR_QUOTE = "SUBCONTRACT_QUOTE_CONFIRMED"
_MARK = "Subcontract quote applied"
_PRIOR = re.compile(r"prior unit cost ([-0-9.]+)")


class SuggestedCostError(ValueError):
    pass


def _q4(value):
    return Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def labour_suggestion(line):
    """The suggestion for a subcontract line, or None when no quote is selected."""
    quote = selected_quote_for_line(line)
    if quote is None or not line.quantity or Decimal(str(line.quantity)) <= 0:
        return None
    suggested = _q4(Decimal(str(quote.amount)) / Decimal(str(line.quantity)))
    applied = bool(line.costing_override_reason and line.costing_override_reason.startswith(_MARK))
    return {
        "kind": "labour",
        "quote_id": quote.id,
        "quote_amount": quote.amount,
        "currency": quote.currency,
        "suggested_unit_cost": suggested,
        "current_unit_cost": _q4(line.unit_cost),
        "applied": applied,
        "differs": _q4(line.unit_cost) != suggested,
        "applied_by": line.costing_override_by if applied else None,
        "applied_at": line.costing_override_at if applied else None,
    }


def apply_labour_suggestion(line_id, *, actor, version, commit=True, includes_profit=False,
                            payable="", quote_id=None):
    actor_name = _human(actor)
    line = _line(line_id, version)
    suggestion = labour_suggestion(line)
    if suggestion is None:
        raise SuggestedCostError("Select a quote on this line first.")
    if suggestion["applied"]:
        raise SuggestedCostError("This quote is already applied to the line.")
    quote = selected_quote_for_line(line)
    if quote_id is not None and str(quote.id) != str(quote_id):
        raise SuggestedCostError("The selected quote changed. Review it again.")
    prior = _q4(line.unit_cost)
    cost = suggestion["suggested_unit_cost"]
    if includes_profit:
        from app.services.embedded_quote import TREATMENT
        from app.services.package_scenario import budgets, package_key_of_section

        if not quote_id or quote.currency != "CAD" or line.code != "GE-SUBCONTRACT" or line.quantity != 1 or (
                line.waste_percent or line.markup_percent):
            raise SuggestedCostError("Choose a single CAD subcontract lump sum with no extra waste or markup.")
        if package_key_of_section(line.section) in budgets(version):
            raise SuggestedCostError("Clear the package budget before fixing this quote price.")
        raw = str(payable or "").strip()
        if not re.fullmatch(r"(?:[0-9]{1,12}|[0-9]{1,3}(?:,[0-9]{3}){1,3})(?:[.][0-9]{1,2})?", raw):
            raise SuggestedCostError("Enter the amount payable in dollars and cents before HST.")
        cost = Decimal(raw.replace(",", ""))
        if not 0 < cost < quote.amount:
            raise SuggestedCostError("Amount payable must be positive and below the quoted price.")
        line.pricing_treatment = TREATMENT
    elif str(payable or "").strip():
        raise SuggestedCostError("Select profit included before entering the amount payable.")
    elif line.pricing_treatment == "RECONFIRM_QUOTE":
        line.pricing_treatment = None
    line.unit_cost = cost
    apply_line_item_calculations(line)
    line.costing_override_reason = "{0}: {1} {2} from quote {3}; prior unit cost {4}".format(
        _MARK, quote.amount, quote.currency, quote.quote_reference, prior
    )
    if includes_profit:
        line.costing_override_reason += f"; profit included, payable {cost:.2f}, profit {quote.amount - cost:.2f}"
    line.costing_override_by = actor_name
    line.costing_override_at = datetime.utcnow()
    db.session.flush()
    if commit:
        db.session.commit()
    return line


def revert_labour_suggestion(line_id, *, actor, version, commit=True):
    actor_name = _human(actor)
    line = _line(line_id, version)
    reason = line.costing_override_reason or ""
    match = _PRIOR.search(reason) if reason.startswith(_MARK) else None
    if match is None:
        raise SuggestedCostError("No applied quote cost to revert on this line.")
    from app.services.embedded_quote import embedded
    if embedded(line):
        line.pricing_treatment = None
    line.unit_cost = Decimal(match.group(1))
    apply_line_item_calculations(line)
    line.costing_override_reason = None
    line.costing_override_by = None
    line.costing_override_at = None
    db.session.flush()
    if commit:
        db.session.commit()
    return line


def material_suggestion(line):
    if (line.line_type or "") != "Cost Item" or line.cost_item is None or line.cost_item.canonical_material_id is None:
        return None
    approval = (
        ContractorCostApproval.query.filter_by(
            organization_id=line.cost_item.organization_id,
            canonical_material_id=line.cost_item.canonical_material_id,
            status=CONTRACTOR_COST_APPROVAL_APPROVED,
        )
        .order_by(ContractorCostApproval.id.desc())
        .first()
    )
    if approval is None or (approval.unit or "").strip().casefold() != (line.unit or "").strip().casefold():
        return None
    return {
        "kind": "material",
        "approval_id": approval.id,
        "suggested_unit_cost": _q4(approval.resolved_amount),
        "current_unit_cost": _q4(line.unit_cost),
        "applied": line.contractor_cost_approval_id == approval.id,
        "differs": _q4(line.unit_cost) != _q4(approval.resolved_amount),
    }


def apply_material_suggestion(line_id, *, actor, version, commit=True):
    line = _line(line_id, version)
    suggestion = material_suggestion(line)
    if suggestion is None:
        raise SuggestedCostError("There is no approved supplier cost for this line.")
    try:
        consume_approved_contractor_cost(
            version,
            estimate_line_item_id=line.id,
            contractor_cost_approval_id=suggestion["approval_id"],
            actor=actor,
            commit=commit,
        )
    except EstimateCostingError as exc:
        raise SuggestedCostError(str(exc)) from exc
    return line


def _human(actor):
    try:
        return assert_human_costing_actor(actor)
    except Exception as exc:
        raise SuggestedCostError(str(exc)) from exc


def _line(line_id, version):
    if not version_is_costing_editable(version):
        raise SuggestedCostError("This estimate version can no longer be changed.")
    for section in version.sections:
        for item in section.line_items:
            if item.id == line_id:
                return item
    raise SuggestedCostError("The estimate line is not on this estimate version.")
