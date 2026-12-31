"""Customer and pricebook CSV import, and scoped CSV export (V2-103, V2-032).

Import is three steps and nothing is written until the third: (1) the file is read and PREVIEWED row by row (new,
already there, or a plain-words problem), (2) the person ticks a confirmation that names the counts, (3) the confirmed
file is read AGAIN against what is in the company now and only the rows that are still new are created. Because step 3
re-reads, pressing the button twice, retrying a half-failed attempt or uploading the same file again creates nothing a
second time. Existing customers and cost items are never changed by an import. Everything is scoped to one company.

Customers are created by the existing ``clients.create_client`` (the same checks as the New customer screen); cost items
follow the same rules as the cost library form."""
from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional

from sqlalchemy.exc import IntegrityError

from app import db
from app.models import Client
from app.models.cost_item import CostItem
from app.services.cost_categories import COST_ITEM_CATEGORIES
from app.services import clients as client_service

MAX_BYTES = 1_000_000
MAX_ROWS = 2000

KINDS = {
    "customers": {"label": "Customers", "required": ("name",),
                  "columns": ("name", "company", "email", "phone", "street_address", "unit", "city", "province_state",
                              "postal_code", "country", "address", "notes"),
                  "preview_columns": ("name", "company", "email", "phone", "street_address", "city")},
    "pricebook": {"label": "Pricebook (cost items)", "required": ("code", "name", "category", "unit", "unit_cost"),
                  "columns": ("code", "name", "category", "unit", "unit_cost", "default_markup_percent", "supplier",
                              "description"),
                  "preview_columns": ("code", "name", "category", "unit", "unit_cost", "default_markup_percent")},
}

# Read-only company records that can be taken out but not loaded back in (an import would bypass estimating rules).
EXPORT_ONLY = {
    "projects": {"label": "Projects", "columns": ("project_number", "name", "customer", "address", "status", "description")},
    "estimates": {"label": "Estimates (current version)", "columns": ("estimate_number", "title", "project", "status", "version_number",
                                                                      "version_status", "subtotal", "tax_percent", "total")},
}

# What a spreadsheet or a QuickBooks export may call each column. Compared after lower-casing and dropping punctuation.
ALIASES = {
    "name": ("name", "customer", "customername", "displayname", "customerdisplayname", "fullname"),
    "company": ("company", "companyname", "business"),
    "email": ("email", "emailaddress", "mainemail"),
    "phone": ("phone", "phonenumber", "phonenumbers", "mainphone", "mobile", "telephone"),
    "street_address": ("streetaddress", "street", "address1", "billingstreet", "billaddr1"),
    "address": ("address", "fulladdress", "addressline", "oneline"),
    "unit": ("unit", "suite", "apt", "address2"),
    "city": ("city", "town", "billingcity"),
    "province_state": ("provincestate", "province", "state", "region", "billingprovince"),
    "postal_code": ("postalcode", "postal", "zip", "zipcode", "postcode"),
    "country": ("country",),
    "notes": ("notes", "note", "memo"),
    "code": ("code", "itemcode", "sku", "partnumber", "part", "itemnumber"),
    "category": ("category", "type", "costtype"),
    # Only a COST column fills the cost. A Price / Unit price column is what the company charges, not what it pays, so it is
    # never read as cost (it is listed as unused, and a file with Price but no Cost is refused).
    "unit_cost": ("unitcost", "cost", "itemcost", "costprice", "purchasecost"),
    "default_markup_percent": ("defaultmarkuppercent", "markuppercent", "markup"),
    "supplier": ("supplier", "vendor", "preferredvendor"),
    "description": ("description", "details"),
}
_ALIAS_LOOKUP = {alias: canonical for canonical, aliases in ALIASES.items() for alias in aliases}
_PRICE_KEYS = {"price", "unitprice", "sellingprice", "saleprice", "retailprice"}

EXCLUSIONS = (
    "Other companies' data: only this company's rows are ever included.",
    "Projects and estimates are exported as a list only (names, status, current-version totals). Estimate lines, sections, overhead, profit and margin settings are not included, and these two lists cannot be imported back.",
    "Proposals, contracts, change orders, invoices and payments: use the Accounting export (invoices and customers for QuickBooks) and each project's documents folder download.",
    "Employee pay, loaded labour rates and cost profiles.",
    "Sign-in accounts, passwords, access settings and signing consent wording.",
    "Signatures, signing requests and the history of who changed what.",
    "Uploaded documents and photos.",
    "Customer sites and contacts other than the main address and the main contact that the import itself makes.",
    "Spreadsheet formulas: any cell that starts with = + - or @ is written with a leading apostrophe so a spreadsheet shows it as text.",
)


class ImportFileError(ValueError):
    """The file as a whole cannot be used; the message is for the person."""


@dataclass
class Row:
    line: int
    values: Dict[str, str]
    status: str = "NEW"           # NEW | EXISTS | ERROR
    messages: List[str] = field(default_factory=list)


@dataclass
class Preview:
    kind: str
    rows: List[Row]
    ignored_columns: List[str]
    sha256: str
    text: str

    @property
    def new(self): return [r for r in self.rows if r.status == "NEW"]
    @property
    def existing(self): return [r for r in self.rows if r.status == "EXISTS"]
    @property
    def errors(self): return [r for r in self.rows if r.status == "ERROR"]


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (header or "").lower())


def canonical(text: str) -> str:
    """One form for hashing and reading: no byte-order mark, line endings LF. A browser sends a textarea back with CRLF;
    the preview's hash and the confirm's hash must agree whichever the file or the browser used."""
    return (text or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")


def decode(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise ImportFileError("That file is too large (1 MB at most). Split it into smaller files.")
    if not data.strip():
        raise ImportFileError("That file is empty.")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return canonical(data.decode(encoding))
        except UnicodeDecodeError:
            continue
    raise ImportFileError("That file could not be read as text. Save it as CSV (comma separated) and try again.")


def template_csv(kind: str) -> str:
    out = io.StringIO()
    csv.writer(out).writerow(KINDS[kind]["columns"])
    return out.getvalue()


def _unguard(value) -> str:
    """Our own export writes a leading apostrophe in front of = + - @ so a spreadsheet shows them as text. Reading the same
    file back removes exactly that apostrophe, so '+Plus Plumbing comes back as +Plus Plumbing and is recognised."""
    text = value or ""
    return text[1:] if len(text) > 1 and text[0] == "'" and text[1] in "=+-@" else text


def _clean(value) -> str:
    return " ".join(str(value or "").split())


MAX_CELL = 10_000
csv.field_size_limit(max(csv.field_size_limit(), MAX_BYTES + 1))


def _delimiter(text: str) -> str:
    """Comma, semicolon or tab, whichever the header line uses most outside quotes (comma when none)."""
    head, quoted, counts = text.split("\n", 1)[0], False, {",": 0, ";": 0, "\t": 0}
    for ch in head:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch in counts:
            counts[ch] += 1
    best = max(counts, key=lambda k: (counts[k], k == ","))
    return best if counts[best] else ","


def _read(kind: str, text: str):
    spec = KINDS[kind]
    reader = csv.reader(io.StringIO(text), delimiter=_delimiter(text), strict=True)
    try:
        header = next(reader)
    except StopIteration:
        raise ImportFileError("That file is empty.")
    except csv.Error as exc:
        raise ImportFileError(f"The first row is not valid CSV ({exc}). Check that every quote is closed.")
    mapping, ignored, named, price_seen = {}, [], {}, False
    for index, name in enumerate(header):
        field_name = _ALIAS_LOOKUP.get(_key(name))
        if kind == "pricebook" and _key(name) in _PRICE_KEYS:
            price_seen = True
            ignored.append(f"{name.strip()} (a selling price is not read as cost)")
        elif field_name in spec["columns"]:
            if field_name in mapping.values():
                raise ImportFileError(f'Two columns look like "{field_name}": "{named[field_name]}" and "{name.strip()}". '
                                      "Keep one, so the right numbers are read.")
            mapping[index] = field_name
            named[field_name] = name.strip()
        elif name.strip():
            ignored.append(name.strip())
    if kind == "pricebook" and price_seen and "unit_cost" not in mapping.values():
        raise ImportFileError("This file has a Price column but no Cost column. Price is what you charge; the pricebook needs "
                              "what you pay. Add a column named Cost (or Unit cost) and try again.")
    missing = [c for c in spec["required"] if c not in mapping.values()]
    if missing:
        raise ImportFileError("The first row must name the columns. Missing: " + ", ".join(missing)
                              + ". Download the blank template to see them.")
    rows, number = [], 1
    while True:
        number += 1
        try:
            raw = next(reader)
        except StopIteration:
            break
        except csv.Error as exc:
            raise ImportFileError(f"The file is not valid CSV near row {number} ({exc}). Check that every quote is closed, "
                                  'and that a value with a comma in it is in quotes, like "4,50".')
        if not any((cell or "").strip() for cell in raw):
            continue
        if len(rows) >= MAX_ROWS:
            raise ImportFileError(f"That file has more than {MAX_ROWS} rows. Split it into smaller files.")
        values = {c: "" for c in spec["columns"]}
        problem = None
        if len(raw) != len(header):
            problem = (f"This row has {len(raw)} values but the header has {len(header)} columns. A value with a comma in it "
                       'must be in quotes (like "1,250.00"); nothing from this row is read.')
        elif any(len(cell) > MAX_CELL for cell in raw):
            problem = f"A value in this row is longer than {MAX_CELL:,} characters; nothing from this row is read."
        else:
            for index, canonical in mapping.items():
                cell = _unguard(raw[index])
                values[canonical] = _clean(cell) if canonical != "notes" else cell.strip()
        rows.append((number, values, problem))
    return rows, ignored


_PLAIN = re.compile(r"^\d+(\.\d{1,2})?$")
_THOUSANDS = re.compile(r"^\d{1,3}(,\d{3})+(\.\d{1,2})?$")
MAX_COST = Decimal("9999999999.99")
MAX_MARKUP = Decimal("1000")


def _money(value: str, label: str, messages: list, *, required: bool, ceiling: Decimal = MAX_COST) -> Optional[Decimal]:
    """Exactly what is written, or a plain message. No guessing: 4,50 is refused (it could be 4.50 or 450), as are
    exponents, NaN, infinity, more than two decimals and anything past the column's size."""
    raw = (value or "").strip()
    text = raw.replace("$", "").replace(" ", "")
    if not text:
        if required:
            messages.append(f"{label} is required.")
        return None
    if _THOUSANDS.match(text):
        text = text.replace(",", "")
    elif "," in text:
        messages.append(f'{label} "{raw}" is ambiguous (4,50 could be 4.50 or 450). Write it with a point for cents, like 4.50, and no thousands commas.')
        return None
    if not _PLAIN.match(text):
        messages.append(f'{label} must be a plain amount like 4.50 (got "{raw}").')
        return None
    number = Decimal(text)
    if not number.is_finite() or number > ceiling:
        messages.append(f"{label} is too large (at most {ceiling:,}).")
        return None
    return number


def _check_customer(org: str, values: Dict[str, str], seen: set) -> Row:
    row = Row(0, values)
    too_long = [f for f in client_service.FIELDS if len(values.get(f, "")) > client_service.LIMITS.get(f, 10000)]
    if too_long:
        row.status = "ERROR"
        row.messages = [f"{f.replace('_', ' ').capitalize()} is longer than {client_service.LIMITS.get(f, 10000)} characters; it would be cut off, so the row is skipped." for f in too_long]
        return row
    try:
        cleaned = client_service._validate({f: client_service._clean(f, values.get(f, "")) for f in client_service.FIELDS})
    except client_service.ClientError as exc:
        row.status, row.messages = "ERROR", [str(exc)]
        return row
    row.values.update({k: v for k, v in cleaned.items() if k in values})
    ident = (cleaned["name"].lower(), cleaned.get("email", "").lower())
    if ident in seen:
        row.status, row.messages = "EXISTS", ["Repeated earlier in this file."]
        return row
    seen.add(ident)
    existing = [c for c in Client.query.filter(Client.organization_id == org).all() if (c.name or "").strip().lower() == ident[0]]
    same = [c for c in existing if (c.email or "").strip().lower() == ident[1]]
    if same:
        row.status, row.messages = "EXISTS", ["Already a customer with this name and email; left as it is."]
    elif existing:
        row.messages = ["Another customer already has this name (different email); this one will be added as a separate customer."]
    return row


def _check_item(org: str, values: Dict[str, str], seen: set, codes: set) -> Row:
    row = Row(0, values)
    msgs: list = []
    code = values["code"]
    if len(code) > 50:
        msgs.append("Code is longer than 50 characters.")
    if len(values["name"]) > 180:
        msgs.append("Name is longer than 180 characters.")
    if values["category"] not in COST_ITEM_CATEGORIES:
        match = next((c for c in COST_ITEM_CATEGORIES if c.lower() == values["category"].lower()), None)
        if match:
            values["category"] = match
        else:
            msgs.append("Category must be one of: " + ", ".join(COST_ITEM_CATEGORIES) + ".")
    for required in ("code", "name", "unit"):
        if not values[required]:
            msgs.append(f"{required.capitalize()} is required.")
    cost = _money(values["unit_cost"], "Unit cost", msgs, required=True)
    markup = _money((values["default_markup_percent"] or "0").replace("%", ""), "Markup percent", msgs, required=False, ceiling=MAX_MARKUP)
    if msgs:
        row.status, row.messages = "ERROR", msgs
        return row
    row.values["unit_cost"], row.values["default_markup_percent"] = str(cost.quantize(Decimal("0.01"))), str((markup or Decimal("0")).quantize(Decimal("0.01")))
    lowered = code.lower()
    if lowered in seen:
        row.status, row.messages = "EXISTS", ["This code is repeated earlier in the file; the first one is used."]
        return row
    seen.add(lowered)
    if lowered in codes:
        row.status, row.messages = "EXISTS", ["A cost item with this code is already in the pricebook; it is not changed."]
    return row


def preview(kind: str, org: str, data_or_text) -> Preview:
    if kind not in KINDS:
        raise ImportFileError("Choose customers or pricebook.")
    text = canonical(data_or_text) if isinstance(data_or_text, str) else decode(data_or_text)
    raw_rows, ignored = _read(kind, text)
    rows, seen = [], set()
    codes = {(c or "").lower() for (c,) in db.session.query(CostItem.code).filter(CostItem.organization_id == org)} if kind == "pricebook" else set()
    for number, values, problem in raw_rows:
        if problem:
            row = Row(number, values, "ERROR", [problem])
            rows.append(row)
            continue
        row = _check_customer(org, values, seen) if kind == "customers" else _check_item(org, values, seen, codes)
        row.line = number
        rows.append(row)
    return Preview(kind, rows, ignored, hashlib.sha256(text.encode("utf-8")).hexdigest(), text)


def apply(kind: str, org: str, text: str, expected_sha256: str) -> dict:
    """Create the rows that are still new. The file is re-read against the company as it is NOW."""
    text = canonical(text)
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != (expected_sha256 or ""):
        raise ImportFileError("The file changed since you previewed it. Upload it again and review the preview.")
    try:
        return _apply_once(kind, org, text)
    except IntegrityError:
        # A second import of an overlapping file saved the same code between our check and our save. Nothing of this
        # attempt was kept; read the company again (the rows the other import made now count as already there) and save the rest.
        db.session.rollback()
        return _apply_once(kind, org, text)


def _give_service_address_and_contact(org: str, client) -> None:
    """So an imported customer can be quoted and sent a quote straight away, without typing them in again: the address that came
    with the customer becomes its service address, and its email or phone becomes its contact. A customer with no address gets
    no service address (the quote screen then says so in words)."""
    from app.services import company_admin as CA

    if client_service.has_structured_address(client):
        CA.add_location(org, client.id, label="Main address", street_address=client.street_address, unit=client.unit,
                        city=client.city, province_state=client.province_state, postal_code=client.postal_code,
                        country=client.country, is_service=True)
    elif (client.address or "").strip():
        CA.add_location(org, client.id, label="Main address", street_address=client.address.strip(), is_service=True)
    if (client.email or "").strip() or (client.phone or "").strip():
        CA.add_contact(org, client.id, name=client.name, email=client.email or None, phone=client.phone or None, is_primary=True)


def _lock_organization(org: str) -> None:
    """A write that changes nothing but takes the lock: on SQLite the database write lock, on Postgres the organisation's row
    lock. A second import waits here, and the preview it takes next sees every row the first one saved."""
    from sqlalchemy import update

    from app.models import Organization

    db.session.execute(update(Organization).where(Organization.id == org).values(id=Organization.id))


def _apply_once(kind: str, org: str, text: str) -> dict:
    created = 0
    try:
        _lock_organization(org)
        current = preview(kind, org, text)
        for row in current.new:
            if kind == "customers":
                made = client_service.create_client(org, {k: row.values.get(k, "") for k in client_service.FIELDS}, commit=False)
                _give_service_address_and_contact(org, made)
            else:
                v = row.values
                db.session.add(CostItem(organization_id=org, code=v["code"], name=v["name"], category=v["category"], unit=v["unit"],
                                        unit_cost=Decimal(v["unit_cost"]), default_markup_percent=Decimal(v["default_markup_percent"]),
                                        supplier=v["supplier"] or None, description=v["description"] or None, is_active=True))
            created += 1
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return {"created": created, "already_there": len(current.existing), "problems": current.errors}


# ------------------------------------------------------------------------------------------------ export
def _safe(value) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _export_records(kind: str, org: str) -> str:
    from app.models import Estimate, Project

    out = io.StringIO()
    writer = csv.writer(out)
    columns = EXPORT_ONLY[kind]["columns"]
    writer.writerow(columns)
    if kind == "projects":
        for p in Project.query.filter_by(organization_id=org).order_by(Project.id):
            client = db.session.get(Client, p.client_id) if p.client_id else None
            client = client if client is not None and client.organization_id == org else None
            row = [p.project_number, p.name, client.name if client else "", p.address, p.status, p.description]
            writer.writerow([_safe(v) for v in row])
    else:
        for e in Estimate.query.filter_by(organization_id=org).order_by(Estimate.id):
            version = e.current_version
            project = db.session.get(Project, e.project_id) if e.project_id else None
            project = project if project is not None and project.organization_id == org else None
            row = [e.estimate_number, e.title, project.name if project else "", e.status,
                   version.version_number if version else "", version.status if version else "",
                   version.subtotal if version else "", version.tax_percent if version else "", version.total if version else ""]
            writer.writerow([_safe(v) for v in row])
    return out.getvalue()


def export_csv(kind: str, org: str) -> str:
    if kind in EXPORT_ONLY:
        return _export_records(kind, org)
    out = io.StringIO()
    writer = csv.writer(out)
    columns = KINDS[kind]["columns"]
    if kind == "customers":
        writer.writerow(columns)
        for c in Client.query.filter_by(organization_id=org).order_by(Client.name, Client.id):
            writer.writerow([_safe(getattr(c, col, "") or "") for col in columns])  # `address` carries a legacy one-line address as it was
    else:
        writer.writerow(list(columns) + ["active"])
        for i in CostItem.query.filter_by(organization_id=org).order_by(CostItem.code):
            writer.writerow([_safe(getattr(i, col, "") if getattr(i, col, "") is not None else "") for col in columns]
                            + ["yes" if i.is_active else "no"])
    return out.getvalue()


def archive_zip(org: str) -> bytes:
    """The two CSV exports plus a manifest (file names, row counts, SHA-256, what is left out) in one ZIP."""
    import json
    import zipfile
    files = {f"{kind}.csv": export_csv(kind, org).encode("utf-8") for kind in (*KINDS, *EXPORT_ONLY)}
    manifest = {"scope": "one company", "organization_id": org,
                "files": [{"name": n, "rows": len(list(csv.reader(io.StringIO(d.decode("utf-8"))))) - 1,
                           "bytes": len(d), "sha256": hashlib.sha256(d).hexdigest()} for n, d in files.items()],
                "excluded": list(EXCLUSIONS)}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
    return buffer.getvalue()
