"""One explicitly confirmed lump-sum subcontract. The quote stays gross, the estimate cost is payable."""
from decimal import Decimal

TREATMENT = "PROFIT_INCLUDED"


def embedded(line):
    return getattr(line, "pricing_treatment", None) == TREATMENT


def confirmed(line, quote):
    return bool(embedded(line) and quote and quote.currency == "CAD"
                and quote.estimate_line_item_id == line.id
                and quote.estimate_version_id == line.section.estimate_version_id
                and quote.organization_id == line.section.estimate_version.estimate.project.organization_id
                and quote.project_id == line.section.estimate_version.estimate.project_id
                and line.code == "GE-SUBCONTRACT" and line.quantity == 1
                and not line.waste_percent and not line.markup_percent
                and 0 < line.extended_cost < quote.amount and line.unit_cost == line.extended_cost)


def price(line):
    from app.services.subcontract_quote import selected_quote_for_line

    if embedded(line):
        quote = selected_quote_for_line(line)
        if confirmed(line, quote):
            return quote.amount
    return None


def split(lines):
    fixed, ordinary = {}, []
    for line in lines:
        amount = price(line)
        if amount is None:
            ordinary.append(line)
        else:
            fixed[line.id] = amount
    return fixed, ordinary


def ordinary_basis(version, direct):
    from app.services.work_packages import participating_lines

    lines = participating_lines(version)
    fixed, _ = split(lines)
    return (direct - sum((item.extended_cost for item in lines if item.id in fixed), Decimal(0)),
            sum(fixed.values(), Decimal(0)))
