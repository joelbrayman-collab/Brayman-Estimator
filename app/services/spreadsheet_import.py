"""Read a Brayman TES workbook ("House TES" sheet) and put its numbers into a project (Joel, 9 Dec 2026).

Rules Joel set: the workbook is read, the person is asked first, and nothing goes into a locked project estimate
without the warning "You are entering changes to a Locked Project Estimate" and a choice of Yes, No or Generate
Change Order. A locked estimate is never edited: Yes makes a new version (the locked one stays as it is); Generate
Change Order makes a Draft change order. Nothing is ever emailed from here.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from io import BytesIO

SPREADSHEET_SUFFIXES = (".xlsx", ".xlsm")
SHEET_NAME = "House TES"
LOCKED_WARNING = "You are entering changes to a Locked Project Estimate"
HUNDRED = Decimal("100")


class SpreadsheetImportError(Exception):
    pass


def is_spreadsheet(filename) -> bool:
    return bool(filename) and str(filename).lower().endswith(SPREADSHEET_SUFFIXES)


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _money(value):
    return (value or Decimal("0")).quantize(Decimal("0.01"))


def parse_tes(data: bytes) -> dict:
    """Return {title, project, lines, subtotal, margin, margin_percent, total, hst, grand_total, warnings}."""
    try:
        import openpyxl

        workbook = openpyxl.load_workbook(BytesIO(data), data_only=True, read_only=False)
    except Exception as exc:  # noqa: BLE001 - any unreadable file is one plain message
        raise SpreadsheetImportError("That spreadsheet could not be read.") from exc
    if SHEET_NAME not in workbook.sheetnames:
        raise SpreadsheetImportError(f'This workbook has no "{SHEET_NAME}" sheet, so there is nothing to read.')
    sheet = workbook[SHEET_NAME]
    title = str(sheet["B2"].value or "Spreadsheet scope").strip().title()
    project_name = str(sheet["C4"].value or "").strip()
    lines, warnings, mode = [], [], "material"
    totals = {}
    for row in range(10, 80):
        label = sheet.cell(row=row, column=2).value
        text = str(label).strip() if label not in (None, "") else ""
        marker = str(sheet.cell(row=row, column=7).value or "").strip().lower()
        amount = _num(sheet.cell(row=row, column=8).value)
        if marker.startswith("sub-total"):
            totals["subtotal"] = amount
            continue
        if marker == "margin":
            totals["margin"] = amount
            continue
        if marker == "total":
            totals["total"] = amount
            continue
        if marker == "hst":
            totals["hst"] = amount
            continue
        if marker.startswith("total tes"):
            totals["grand_total"] = amount
            continue
        if text.upper() == "LABOUR":
            mode = "labour"
            continue
        if not text or amount is None:
            if text and amount is None and mode == "material" and row > 14:
                warnings.append(f"Row {row} ({text}) has no amount and was skipped.")
            continue
        if amount == 0:
            continue  # a line the estimator left at zero is not part of the price
        qty = _num(sheet.cell(row=row, column=6).value) or Decimal("0")
        unit = str(sheet.cell(row=row, column=7).value or "").strip()
        if mode == "labour":
            quantity, unit = (qty if qty > 0 else Decimal("1")), "hr"
        else:
            quantity, unit = (qty if qty > 0 else Decimal("1")), (unit or "ea")
            if qty <= 0:
                warnings.append(f"{text}: no quantity in the sheet, entered as 1 at the full amount.")
        lines.append({
            "kind": mode, "description": text, "quantity": quantity, "unit": unit,
            "unit_cost": (amount / quantity).quantize(Decimal("0.0001")), "amount": _money(amount),
        })
    if not lines:
        raise SpreadsheetImportError("No priced lines were found on the House TES sheet.")
    subtotal = _money(sum((line["amount"] for line in lines), Decimal("0")))
    if totals.get("subtotal") is not None and _money(totals["subtotal"]) != subtotal:
        warnings.append(f"The sheet's subtotal ({_money(totals['subtotal'])}) differs from the lines ({subtotal}).")
    margin = _money(totals["margin"]) if totals.get("margin") is not None else Decimal("0.00")
    percent = (margin / subtotal * HUNDRED).quantize(Decimal("0.01")) if subtotal else Decimal("0")
    total = _money(totals["total"]) if totals.get("total") is not None else subtotal + margin
    return {
        "title": title, "project": project_name, "lines": lines, "subtotal": subtotal, "margin": margin,
        "margin_percent": percent, "total": total,
        "hst": _money(totals["hst"]) if totals.get("hst") is not None else None,
        "grand_total": _money(totals["grand_total"]) if totals.get("grand_total") is not None else None,
        "warnings": warnings,
    }


def project_estimate_state(project):
    """(estimate, current version, locked?) for the project's estimate; (None, None, False) if it has none."""
    from app.models import Estimate
    from app.services.monitor import _version_is_locked

    estimate = Estimate.query.filter_by(project_id=project.id).order_by(Estimate.id.desc()).first()
    version = estimate.current_version if estimate else None
    return estimate, version, _version_is_locked(version)


def add_as_section(version, parsed):
    from app.services import estimate_builder as builder

    section = builder.create_section(version, name=parsed["title"],
                                     description="Read from the uploaded spreadsheet (House TES sheet).")
    for line in parsed["lines"]:
        builder.add_manual_line(section, line_type="Custom", description=line["description"],
                                quantity=line["quantity"], unit=line["unit"], unit_cost=line["unit_cost"],
                                notes="Labour" if line["kind"] == "labour" else None)
    builder.recalculate_version(version)
    return section


def company_labour_rate(organization_id):
    """The company's approved labour rate per hour (None if none is set)."""
    from app.services import estimate_economics as ee

    try:
        return ee.company_defaults(organization_id)["labour_rate"]
    except Exception:  # noqa: BLE001 - no rate set: the sheet's own rate is used
        return None


def with_labour_rate(parsed, rate):
    """Copy of parsed with every labour line priced at ``rate`` per hour; totals and margin recomputed."""
    if rate is None:
        return parsed
    lines = []
    for line in parsed["lines"]:
        if line["kind"] == "labour":
            line = dict(line, unit_cost=Decimal(rate), amount=_money(line["quantity"] * Decimal(rate)))
        lines.append(line)
    subtotal = _money(sum((l["amount"] for l in lines), Decimal("0")))
    margin = _money(subtotal * parsed["margin_percent"] / HUNDRED)
    return dict(parsed, lines=lines, subtotal=subtotal, margin=margin, total=subtotal + margin, hst=None,
                grand_total=None)


def apply_import(project, parsed, choice, *, organization_id):
    """choice: "new_version" | "change_order". Returns (kind, object)."""
    from app import db
    from app.services.pricing_engine import BUCKET_LABOUR, BUCKET_MATERIAL

    estimate, version, locked = project_estimate_state(project)
    if choice == "change_order":
        from app.project_controls import services as controls

        order = controls.create_change_order(
            project=project, title=f"{parsed['title']} (from spreadsheet)",
            description="Numbers read from the uploaded spreadsheet. Held as a draft for review; not sent to anyone.",
            reason="Added scope from spreadsheet", estimate_version=version if locked else None,
            markup_percent=parsed["margin_percent"], organization_id=organization_id, commit=False)
        for line in parsed["lines"]:
            controls.add_change_order_item(order, description=line["description"], quantity=line["quantity"],
                                           unit=line["unit"], unit_price=line["unit_cost"],
                                           organization_id=organization_id,
                                           cost_kind=(BUCKET_LABOUR if line["kind"] == "labour" else BUCKET_MATERIAL))
        db.session.commit()
        return "change_order", order
    if estimate is None or version is None:
        raise SpreadsheetImportError("This project has no estimate to add the numbers to.")
    if locked:
        from app.services.estimates import clone_current_version

        version = clone_current_version(
            estimate, version_label=None,
            revision_reason=f"{parsed['title']} added from spreadsheet (previous version stays locked)")
        db.session.flush()
    add_as_section(version, parsed)
    db.session.commit()
    return "estimate_version", version
