from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
import re

from app import db
from app.models.estimate import Estimate, EstimateVersion
from app.models.proposal import (
    customer_line_note,
    PROPOSAL_STATUSES,
    Proposal,
    ProposalLineItem,
    ProposalSection,
    ProposalTemplate,
)
from app.services.brand_profile import (
    BrandProfileServiceError,
    maybe_freeze_proposal_brand_snapshot,
)
from app.services.estimate_output import named_method_governs
from app.services.organization_records import (
    acting_organization_id,
    require_organization_estimate,
    require_organization_estimate_version,
    require_organization_owned,
)
from app.services.organizations import get_current_organization_id


class ProposalServiceError(Exception):
    """Raised when a proposal operation cannot be completed."""


ACCEPTED_PROPOSAL_LOCKED_MESSAGE = (
    "This proposal is Accepted and is locked. It cannot be edited or "
    "have its status changed. Corrections require a future void, "
    "supersede, or revision workflow that preserves this snapshot."
)

DEFAULT_PROPOSAL_VALIDITY_DAYS = 30

_DRAFT_WORDING_RE = re.compile(r"\bdraft\s+wording\b|\[\s*_+\s*\]", re.IGNORECASE)
_INTERNAL_TRAVEL_RE = re.compile(
    r"\b(?:vehicle\s+travel|paid\s+travel\s+time|round\s+trips?)\b|GE-PASSTHROUGH",
    re.IGNORECASE,
)
_COSTING_TAIL_RE = re.compile(
    r",?\s*(?:at\s+\d{4}\s+CRA\s+rate\s*)?\$[\d,]+(?:\.\d+)?.*$",
    re.IGNORECASE,
)
_SUPPLIER_BEFORE_PRICE_RE = re.compile(
    r",\s*[A-Z][A-Za-z0-9&'.\-\s]{1,40}(?=,\s*\$[\d,])",
)
_CREW_IN_PARENS_RE = re.compile(
    r"\(\s*\d+\s*(?:men|man|crew|workers?)\s*,\s*([^)]+)\)",
    re.IGNORECASE,
)
_CREW_ONLY_PARENS_RE = re.compile(
    r"\s*\(\s*\d+\s*(?:men|man|crew|workers?)\b[^)]*\)",
    re.IGNORECASE,
)
_CALC_PARENS_RE = re.compile(
    r"\s*\([^)]*(?:\bwaste\b|\bsq\s*ft\b|\bstaples/\w+|\bround\s+trips?\b|\bestimated\s+\d+\s+bags?\b)[^)]*\)",
    re.IGNORECASE,
)
_LABOUR_PREFIX_RE = re.compile(r"^\s*labour\s*[—–\-:]\s*", re.IGNORECASE)
_CONTACT_SENTENCE_RE = re.compile(
    r"\s*(?:Homeowner|Client\s+contact)\s*:[^.]*\.?",
    re.IGNORECASE,
)

_PROPOSAL_WORDING_FIELDS = (
    ("title", "Title"),
    ("intro_text", "Introduction"),
    ("scope_intro", "Scope of work"),
    ("exclusions", "Exclusions"),
    ("clarifications", "Clarifications"),
    ("schedule_text", "Schedule"),
    ("payment_terms", "Payment terms"),
    ("warranty_text", "Warranty"),
    ("acceptance_text", "Acceptance"),
)


def proposal_draft_wording_blockers(proposal) -> list[str]:
    """Block freeze/send while any customer-facing field still holds DRAFT WORDING or [__] blanks."""
    if proposal is None:
        return []
    flagged = []
    for attr, label in _PROPOSAL_WORDING_FIELDS:
        value = getattr(proposal, attr, None) or ""
        if _DRAFT_WORDING_RE.search(value):
            flagged.append(label)
    show_allowances = bool(getattr(proposal, "show_allowances", True))
    line_flagged = False
    for section in getattr(proposal, "sections", None) or []:
        if _DRAFT_WORDING_RE.search(getattr(section, "name", None) or "") or _DRAFT_WORDING_RE.search(
            getattr(section, "description", None) or ""
        ):
            line_flagged = True
            break
        for item in getattr(section, "line_items", None) or []:
            if not show_allowances and (getattr(item, "item_type", None) or "") == "Allowance":
                continue
            if _DRAFT_WORDING_RE.search(
                getattr(item, "description", None) or ""
            ) or _DRAFT_WORDING_RE.search(
                customer_line_note(getattr(item, "notes", None)) or ""
            ):
                line_flagged = True
                break
        if line_flagged:
            break
    if line_flagged:
        flagged.append("Line items")
    if not flagged:
        return []
    return [
        "Remove draft wording and [__] blanks before issuing ("
        + ", ".join(flagged)
        + ")."
    ]


def _is_internal_travel_line(line) -> bool:
    code = getattr(line, "code", None) or ""
    desc = getattr(line, "description", None) or ""
    return bool(_INTERNAL_TRAVEL_RE.search(code) or _INTERNAL_TRAVEL_RE.search(desc))


def _sanitize_customer_line(description: str) -> str:
    """Strip internal rates, wholesale prices, supplier names, waste math, and crew counts."""
    text = (description or "").strip()
    if not text:
        return ""
    text = _SUPPLIER_BEFORE_PRICE_RE.sub("", text)
    text = _COSTING_TAIL_RE.sub("", text)
    text = _CALC_PARENS_RE.sub("", text)
    text = _CREW_IN_PARENS_RE.sub(r"(\1)", text)
    text = _CREW_ONLY_PARENS_RE.sub("", text)
    text = _LABOUR_PREFIX_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" ,;:-—–")
    return text


def _clean_project_scope_summary(description: str | None) -> str:
    text = (description or "").strip()
    if not text:
        return ""
    text = _CONTACT_SENTENCE_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    if text and text[-1] not in ".!?":
        text += "."
    return text


def generate_estimate_proposal_wording(
    estimate, version, *, show_allowances: bool = True
) -> dict:
    """Generate per-estimate customer-facing scope, exclusions, and clarifications.

    Nothing job-specific is read from ProposalTemplate: every sentence comes from this
    estimate's own project summary, governed work packages, participating line items,
    customer-safe notes, and subcontract quotes.
    """
    from app.services.work_packages import customer_scope, section_participates

    project = estimate.project
    project_summary = _clean_project_scope_summary(getattr(project, "description", None))
    scope_data = customer_scope(version)

    scope_bullets: list[str] = []
    seen_scope: set[str] = set()

    def _add_scope(item: str) -> None:
        cleaned = item.strip()
        key = cleaned.lower()
        if cleaned and key not in seen_scope:
            seen_scope.add(key)
            scope_bullets.append(cleaned)

    for section in version.sections:
        if not section_participates(section):
            continue
        for line in section.line_items:
            if not show_allowances and (line.line_type or "").lower() == "allowance":
                continue
            if _is_internal_travel_line(line):
                continue
            cleaned = _sanitize_customer_line(line.description)
            if cleaned:
                _add_scope(cleaned)

    if not scope_bullets and scope_data.get("included"):
        for pkg in scope_data["included"]:
            desc = (pkg.get("description") or "").strip()
            _add_scope(f"{pkg['name']}: {desc}" if desc else pkg["name"])

    scope_parts: list[str] = []
    if project_summary:
        scope_parts.append(project_summary)
    if scope_bullets:
        scope_parts.append("\n".join(f"- {b}" for b in scope_bullets))
    scope_intro = "\n\n".join(scope_parts) or None

    exclusions_items: list[str] = []
    seen_excl: set[str] = set()

    def _add_exclusion(item: str) -> None:
        cleaned = item.strip()
        key = cleaned.lower()
        if cleaned and key not in seen_excl:
            seen_excl.add(key)
            exclusions_items.append(cleaned)

    for excl in scope_data.get("excluded") or []:
        _add_exclusion(f"{excl['name']}: {excl['text']}")

    combined_context = f"{project.name or ''} {project.description or ''}".lower()
    is_labour_only = "labour only" in combined_context or "labor only" in combined_context
    has_supplied_flooring_phrase = bool(
        re.search(
            r"\b(?:client|owner)[\s-]+supplied\s+(?:hardwood|flooring)\b",
            combined_context,
        )
    )
    has_flooring_supply_line = any(
        (line.line_type or "").lower() == "material"
        and any(
            kw in (line.description or "").lower()
            for kw in (
                "hardwood flooring",
                "engineered flooring",
                "vinyl flooring",
                "laminate flooring",
                "flooring supply",
            )
        )
        for section in version.sections
        if section_participates(section)
        for line in section.line_items
    )
    has_flooring_context = "flooring" in combined_context or "hardwood" in combined_context
    has_client_supplied = (
        "client-supplied" in combined_context or "owner-supplied" in combined_context
    )

    if (
        has_supplied_flooring_phrase or (is_labour_only and has_flooring_context)
    ) and not has_flooring_supply_line:
        _add_exclusion(
            "Supply of flooring materials (client-supplied; labour-only installation)."
        )
    elif is_labour_only:
        _add_exclusion(
            "Supply of client-supplied materials (labour-only installation)."
        )
    elif has_client_supplied:
        _add_exclusion("Supply of client-supplied materials.")

    exclusions = "\n".join(f"- {e}" for e in exclusions_items) if exclusions_items else None

    clarifications_items: list[str] = []
    seen_clar: set[str] = set()

    def _add_clarification(item: str) -> None:
        cleaned = item.strip()
        key = cleaned.lower()
        if cleaned and key not in seen_clar:
            seen_clar.add(key)
            clarifications_items.append(cleaned)

    has_allowance = False
    for section in version.sections:
        if not section_participates(section):
            continue
        for line in section.line_items:
            is_allowance = (line.line_type or "").lower() == "allowance"
            if is_allowance and not show_allowances:
                continue
            if is_allowance:
                has_allowance = True
            safe_note = customer_line_note(line.notes)
            if safe_note:
                _add_clarification(safe_note)
            raw_desc = (line.description or "").lower()
            if "grind" in raw_desc and "level" in raw_desc and "1 day" in raw_desc:
                _add_clarification(
                    "Concrete grinding and levelling allowance is based on 1 day of prep; "
                    "additional substrate remediation, if required, will be priced by written change order."
                )

    if has_allowance:
        _add_clarification(
            "Allowance items are subject to final selection and actual cost reconciliation."
        )

    clarifications = (
        "\n".join(f"- {c}" for c in clarifications_items)
        if clarifications_items
        else None
    )

    return {
        "intro_text": None,
        "scope_intro": scope_intro,
        "exclusions": exclusions,
        "clarifications": clarifications,
        "schedule_text": None,
    }


def is_proposal_immutable(proposal):
    """Return True when the proposal must not be mutated."""
    return proposal is not None and proposal.status == "Accepted"


def ensure_proposal_mutable(proposal):
    """Raise if the proposal is Accepted and therefore immutable."""
    if is_proposal_immutable(proposal):
        raise ProposalServiceError(ACCEPTED_PROPOSAL_LOCKED_MESSAGE)
    return proposal


def _require_proposal_numbering_organization_id(organization_id=None):
    """Resolve numbering organization; never guess from unrelated rows."""
    if organization_id is not None and not str(organization_id).strip():
        raise ProposalServiceError("Organization is required.")
    org_id = acting_organization_id(organization_id)
    if not org_id:
        raise ProposalServiceError("Organization is required.")
    return org_id


def suggest_next_proposal_number(year=None, organization_id=None):
    """Return the next org-scoped proposal number in PROP-YYYY-NNNN format."""
    org_id = _require_proposal_numbering_organization_id(organization_id)
    year = year or datetime.utcnow().year
    prefix = f"PROP-{year}-"
    pattern = re.compile(rf"^PROP-{year}-(\d+)$", re.IGNORECASE)

    max_sequence = 0
    proposals = Proposal.query.filter(
        Proposal.organization_id == org_id,
        Proposal.proposal_number.ilike(f"{prefix}%"),
    ).all()

    for proposal in proposals:
        match = pattern.match(proposal.proposal_number.strip())
        if match:
            max_sequence = max(max_sequence, int(match.group(1)))

    return f"{prefix}{max_sequence + 1:04d}"


def get_default_template(organization_id=None):
    org_id = organization_id or get_current_organization_id()
    return ProposalTemplate.query.filter_by(organization_id=org_id, is_default=True, is_active=True).first()


def get_active_templates(organization_id=None):
    org_id = organization_id or get_current_organization_id()
    return (
        ProposalTemplate.query.filter_by(organization_id=org_id, is_active=True)
        .order_by(ProposalTemplate.name.asc())
        .all()
    )


def _clear_other_defaults(organization_id=None, exclude_id=None):
    org_id = organization_id or get_current_organization_id()
    query = ProposalTemplate.query.filter_by(organization_id=org_id, is_default=True)
    if exclude_id is not None:
        query = query.filter(ProposalTemplate.id != exclude_id)
    for template in query.all():
        template.is_default = False


def create_proposal_template(**fields):
    org_id = fields.get("organization_id") or get_current_organization_id()
    name = (fields.get("name") or "").strip()
    if not name:
        raise ProposalServiceError("Template name is required.")
    if ProposalTemplate.query.filter_by(organization_id=org_id, name=name).first():
        raise ProposalServiceError(
            f'A proposal template named "{name}" already exists.'
        )

    is_default = bool(fields.get("is_default"))
    is_active = fields.get("is_active", True)
    if is_default and not is_active:
        raise ProposalServiceError("The default template must be active.")

    if is_default:
        _clear_other_defaults(organization_id=org_id)

    template = ProposalTemplate(
        organization_id=org_id,
        name=name,
        description=(fields.get("description") or "").strip() or None,
        company_name=(fields.get("company_name") or "").strip() or None,
        company_address=(fields.get("company_address") or "").strip() or None,
        company_phone=(fields.get("company_phone") or "").strip() or None,
        company_email=(fields.get("company_email") or "").strip() or None,
        company_website=(fields.get("company_website") or "").strip() or None,
        logo_path=(fields.get("logo_path") or "").strip() or None,
        primary_color=(fields.get("primary_color") or "").strip() or None,
        accent_color=(fields.get("accent_color") or "").strip() or None,
        default_intro_text=(fields.get("default_intro_text") or "").strip() or None,
        default_scope_intro=(fields.get("default_scope_intro") or "").strip() or None,
        default_exclusions=(fields.get("default_exclusions") or "").strip() or None,
        default_clarifications=(
            fields.get("default_clarifications") or ""
        ).strip()
        or None,
        default_schedule_text=(
            fields.get("default_schedule_text") or ""
        ).strip()
        or None,
        default_payment_terms=(
            fields.get("default_payment_terms") or ""
        ).strip()
        or None,
        default_warranty_text=(
            fields.get("default_warranty_text") or ""
        ).strip()
        or None,
        default_acceptance_text=(
            fields.get("default_acceptance_text") or ""
        ).strip()
        or None,
        show_detailed_pricing=bool(fields.get("show_detailed_pricing", True)),
        show_section_totals=bool(fields.get("show_section_totals", True)),
        show_allowances=bool(fields.get("show_allowances", True)),
        show_tax=bool(fields.get("show_tax", True)),
        is_default=is_default,
        is_active=bool(is_active),
    )
    db.session.add(template)
    db.session.commit()
    return template


def update_proposal_template(template, **fields):
    name = fields.get("name")
    if name is not None:
        name = name.strip()
        if not name:
            raise ProposalServiceError("Template name is required.")
        duplicate = ProposalTemplate.query.filter(
            ProposalTemplate.organization_id == template.organization_id,
            ProposalTemplate.name == name,
            ProposalTemplate.id != template.id,
        ).first()
        if duplicate:
            raise ProposalServiceError(
                f'A proposal template named "{name}" already exists.'
            )
        template.name = name

    text_fields = (
        "description",
        "company_name",
        "company_address",
        "company_phone",
        "company_email",
        "company_website",
        "logo_path",
        "primary_color",
        "accent_color",
        "default_intro_text",
        "default_scope_intro",
        "default_exclusions",
        "default_clarifications",
        "default_schedule_text",
        "default_payment_terms",
        "default_warranty_text",
        "default_acceptance_text",
    )
    for field in text_fields:
        if field in fields:
            value = (fields.get(field) or "").strip() or None
            setattr(template, field, value)

    for field in (
        "show_detailed_pricing",
        "show_section_totals",
        "show_allowances",
        "show_tax",
        "is_active",
        "is_default",
    ):
        if field in fields:
            setattr(template, field, bool(fields[field]))

    if template.is_default and not template.is_active:
        raise ProposalServiceError("The default template must be active.")

    if template.is_default:
        _clear_other_defaults(organization_id=template.organization_id, exclude_id=template.id)

    db.session.commit()
    return template


def set_default_template(template):
    if not template.is_active:
        raise ProposalServiceError("Cannot set an inactive template as default.")
    _clear_other_defaults(organization_id=template.organization_id, exclude_id=template.id)
    template.is_default = True
    db.session.commit()
    return template


def toggle_template_active(template):
    if template.is_active and template.is_default:
        raise ProposalServiceError(
            "Cannot deactivate the default template. Set another default first."
        )
    template.is_active = not template.is_active
    db.session.commit()
    return template


def _job_address(project):
    from app.services.contract_generation import _location_address

    return (project.address or "").strip() or _location_address(project) or None


def build_proposal_snapshot(estimate, version, template):
    """Return snapshot dict from estimate/version/template without persisting."""
    project = estimate.project
    client = project.client
    pricing = getattr(version, "pricing_snapshot", None)

    if named_method_governs(pricing):
        subtotal = Decimal(pricing.pre_tax_selling_price or 0)
        overhead_percent = Decimal("0")
        profit_percent = Decimal("0")
        tax_percent = Decimal(pricing.tax_percent or 0)
        overhead_amount = Decimal("0")
        profit_amount = Decimal("0")
        tax_amount = Decimal(pricing.tax_amount or 0)
        total = Decimal(pricing.customer_total or 0)
    else:
        subtotal = Decimal(version.subtotal or 0)
        overhead_percent = Decimal(version.overhead_percent or 0)
        profit_percent = Decimal(version.profit_percent or 0)
        tax_percent = Decimal(version.tax_percent or 0)
        overhead_amount = version.overhead_amount
        profit_amount = version.profit_amount
        tax_amount = version.tax_amount
        total = Decimal(version.total or 0)

    wording = generate_estimate_proposal_wording(
        estimate, version, show_allowances=bool(template.show_allowances)
    )

    return {
        "client_name": client.name,
        "client_company": client.company,
        "client_address": client.address,
        "client_email": client.email,
        "client_phone": client.phone,
        "project_name": project.name,
        # The free-text address, else the structured job location: the same fallback as the contract
        # and the purchase order (21 Oct 2026). Frozen on the proposal when it is created.
        "project_address": _job_address(project),
        "estimate_number": estimate.estimate_number,
        "estimate_version_number": version.version_number,
        "estimate_version_label": version.version_label,
        "subtotal": subtotal,
        "overhead_percent": overhead_percent,
        "profit_percent": profit_percent,
        "tax_percent": tax_percent,
        "overhead_amount": overhead_amount,
        "profit_amount": profit_amount,
        "tax_amount": tax_amount,
        "total": total,
        "intro_text": wording["intro_text"],
        "scope_intro": wording["scope_intro"],
        "exclusions": wording["exclusions"],
        "clarifications": wording["clarifications"],
        "schedule_text": wording["schedule_text"],
        "payment_terms": template.default_payment_terms,
        "warranty_text": template.default_warranty_text,
        "acceptance_text": template.default_acceptance_text,
        "valid_until": date.today() + timedelta(days=DEFAULT_PROPOSAL_VALIDITY_DAYS),
        "show_detailed_pricing": template.show_detailed_pricing,
        "show_section_totals": template.show_section_totals,
        "show_allowances": template.show_allowances,
        "show_tax": template.show_tax,
        "title": f"{estimate.title} — Proposal",
    }


def _as_money(value):
    return Decimal(value or 0).quantize(Decimal("0.01"))


def _as_decimal(value, default="0"):
    if value is None or value == "":
        return Decimal(default)
    return Decimal(value)


def apply_proposal_line_calculations(line_item):
    quantity = _as_decimal(line_item.quantity)
    unit_cost = _as_decimal(line_item.unit_cost)
    markup_percent = _as_decimal(line_item.markup_percent)

    extended_cost = quantity * unit_cost
    unit_price = unit_cost * (Decimal("1") + markup_percent / Decimal("100"))
    extended_price = quantity * unit_price

    line_item.extended_cost = _as_money(extended_cost)
    line_item.unit_price = unit_price.quantize(Decimal("0.0001"))
    line_item.extended_price = _as_money(extended_price)
    return line_item


def recalculate_proposal(proposal, *, allow_when_accepted=False):
    """Recalculate section and proposal totals from snapshot line items.

    ``allow_when_accepted`` is only for the initial create-time snapshot path,
    which may persist a proposal that is already marked Accepted.
    """
    if not allow_when_accepted:
        ensure_proposal_mutable(proposal)
    sections = (
        ProposalSection.query.filter_by(proposal_id=proposal.id)
        .order_by(ProposalSection.sort_order.asc(), ProposalSection.id.asc())
        .all()
    )
    subtotal = Decimal("0")
    for section in sections:
        line_items = (
            ProposalLineItem.query.filter_by(proposal_section_id=section.id)
            .order_by(
                ProposalLineItem.sort_order.asc(),
                ProposalLineItem.id.asc(),
            )
            .all()
        )
        section_total = Decimal("0")
        for line_item in line_items:
            apply_proposal_line_calculations(line_item)
            section_total += Decimal(line_item.extended_price or 0)
        section.subtotal = _as_money(section_total)
        subtotal += section.subtotal

    proposal.subtotal = _as_money(subtotal)
    overhead_percent = _as_decimal(proposal.overhead_percent)
    profit_percent = _as_decimal(proposal.profit_percent)
    tax_percent = _as_decimal(proposal.tax_percent)

    overhead_amount = _as_money(proposal.subtotal * overhead_percent / Decimal("100"))
    profit_amount = _as_money(
        (proposal.subtotal + overhead_amount) * profit_percent / Decimal("100")
    )
    tax_amount = _as_money(
        (proposal.subtotal + overhead_amount + profit_amount)
        * tax_percent
        / Decimal("100")
    )
    proposal.overhead_amount = overhead_amount
    proposal.profit_amount = profit_amount
    proposal.tax_amount = tax_amount
    proposal.total = _as_money(
        proposal.subtotal + overhead_amount + profit_amount + tax_amount
    )
    return proposal


def _apply_named_method_customer_totals(proposal, pricing_snapshot):
    """Copy frozen snapshot commercial totals. Do not restack markup/OH/profit."""
    proposal.subtotal = _as_money(pricing_snapshot.pre_tax_selling_price)
    proposal.overhead_percent = Decimal("0")
    proposal.profit_percent = Decimal("0")
    proposal.overhead_amount = Decimal("0.00")
    proposal.profit_amount = Decimal("0.00")
    proposal.tax_percent = _as_decimal(pricing_snapshot.tax_percent)
    proposal.tax_amount = _as_money(pricing_snapshot.tax_amount)
    proposal.total = _as_money(pricing_snapshot.customer_total)
    return proposal


def governed_scope_snapshot_json(version):
    """The customer scope frozen into the proposal (30 Oct 2026): Included and Excluded / By Others, from the same
    work-package selections that set the price. None when the estimate is not governed by selected work."""
    import json

    from app.services.work_packages import customer_scope

    scope = customer_scope(version)
    if not scope["governed"]:
        return None
    return json.dumps({
        "included": [{"name": i["name"], "description": i.get("description") or "", "shared": bool(i.get("shared"))}
                     for i in scope["included"]],
        "excluded": [{"name": x["name"], "responsible": x["responsible"], "text": x["text"]}
                     for x in scope["excluded"]],
    }, sort_keys=True)


def snapshot_estimate_version_content(proposal, version):
    """Copy estimate sections/line items into independent proposal snapshots. Work excluded from Brayman's price
    (30 Oct 2026) is not priced on the proposal; it is listed under Excluded / By Others instead."""
    from app.services.work_packages import section_participates

    pricing = getattr(version, "pricing_snapshot", None)
    use_named_allocation = named_method_governs(pricing)

    for section in version.sections:
        if not section_participates(section):
            continue
        proposal_section = ProposalSection(
            proposal_id=proposal.id,
            sort_order=section.sort_order,
            name=section.name,
            description=section.description,
            subtotal=_as_decimal(section.subtotal),
        )
        db.session.add(proposal_section)
        db.session.flush()

        for item in section.line_items:
            quantity = _as_decimal(item.quantity)
            waste = _as_decimal(item.waste_percent)
            # Bake waste into unit_cost so later draft recalc stays independent.
            unit_cost = _as_decimal(item.unit_cost) * (
                Decimal("1") + waste / Decimal("100")
            )

            if use_named_allocation:
                extended_price = _as_money(item.sell_price)
                if quantity != 0:
                    unit_price = (
                        Decimal(item.sell_price or 0) / quantity
                    ).quantize(Decimal("0.0001"))
                else:
                    unit_price = _as_money(item.sell_price)
                line_item = ProposalLineItem(
                    proposal_section_id=proposal_section.id,
                    sort_order=item.sort_order,
                    source_line_item_id=item.id,
                    item_type=item.line_type,
                    description=item.description,
                    quantity=quantity,
                    unit=item.unit,
                    unit_cost=unit_cost,
                    unit_price=unit_price,
                    markup_percent=Decimal("0"),
                    extended_cost=_as_decimal(item.extended_cost),
                    extended_price=extended_price,
                    notes=customer_line_note(item.notes),
                )
            else:
                markup = _as_decimal(item.markup_percent)
                unit_price = unit_cost * (Decimal("1") + markup / Decimal("100"))
                line_item = ProposalLineItem(
                    proposal_section_id=proposal_section.id,
                    sort_order=item.sort_order,
                    source_line_item_id=item.id,
                    item_type=item.line_type,
                    description=item.description,
                    quantity=quantity,
                    unit=item.unit,
                    unit_cost=unit_cost,
                    unit_price=unit_price,
                    markup_percent=markup,
                    extended_cost=_as_decimal(item.extended_cost),
                    extended_price=_as_decimal(item.sell_price),
                    notes=customer_line_note(item.notes),
                )
                apply_proposal_line_calculations(line_item)
            db.session.add(line_item)

    db.session.flush()
    if use_named_allocation:
        _apply_named_method_customer_totals(proposal, pricing)
        for proposal_section in (
            ProposalSection.query.filter_by(proposal_id=proposal.id)
            .order_by(ProposalSection.sort_order.asc(), ProposalSection.id.asc())
            .all()
        ):
            section_total = Decimal("0")
            for line_item in proposal_section.line_items:
                section_total += Decimal(line_item.extended_price or 0)
            proposal_section.subtotal = _as_money(section_total)
    else:
        # Create-time snapshot may run while status is already Accepted.
        recalculate_proposal(proposal, allow_when_accepted=True)



ISSUE_STATUSES = ("Issued", "Accepted")


def proposal_issue_blockers(version):
    """Why a priced proposal for this version cannot be issued yet (Joel, 14 Oct 2026).

    A version with priced lines needs current approved costing and a current
    pricing snapshot by a named method before its proposal is issued or accepted.
    A version with no priced lines (for example a text-only or allowance-free
    draft) has nothing to approve. Draft creation and editing are not affected,
    and documents already issued are never re-checked.
    """
    from app.services.estimate_costing import (
        PRICING_STATUS_CURRENT,
        current_costing_snapshot,
        iter_version_line_items,
        pricing_consume_status,
        working_matches_costing_snapshot,
    )
    from app.services.estimate_output import named_method_governs

    # Guided Estimating (Joel, 23 Oct 2026): a guided estimate's proposal is not issued while an included stage
    # has no confirmed cost, approved allowance or authorized exclusion.
    from app.services.guided_estimating import guided_issue_blockers

    guided = guided_issue_blockers(version)
    from app.services.estimate_costing import iter_priced_line_items

    priced = [line for line in iter_priced_line_items(version) if Decimal(line.extended_cost or 0) != 0]
    if not priced:
        from app.services.work_packages import customer_scope

        scope = customer_scope(version)
        if scope["governed"] and scope["excluded"] and not any(i.get("sell_price") for i in scope["included"]):
            return list(guided) + ["All of the work is excluded from Brayman's price. Include some work first."]
        return guided
    blockers = list(guided)
    costing = current_costing_snapshot(version)
    if costing is None:
        blockers.append("Approve the estimate's costing.")
    elif not working_matches_costing_snapshot(version, costing):
        blockers.append("The estimate changed after its costing was approved. Approve the costing again.")
    pricing = getattr(version, "pricing_snapshot", None)
    if pricing is None or not named_method_governs(pricing):
        blockers.append("Apply the company pricing policy to the estimate.")
    elif pricing_consume_status(version) != PRICING_STATUS_CURRENT:
        blockers.append("The pricing is out of date. Apply the company pricing policy again.")
    return blockers


def _require_issue_approvals(version):
    blockers = proposal_issue_blockers(version)
    if blockers:
        raise ProposalServiceError("This proposal cannot be issued yet. " + " ".join(blockers))

def _require_prices_from_current_pricing(proposal):
    """A draft copied before the current pricing was applied cannot be issued with old prices."""
    from app.services.estimate_output import named_method_governs

    pricing = getattr(proposal.estimate_version, "pricing_snapshot", None)
    if not proposal_issue_blockers(proposal.estimate_version) and named_method_governs(pricing):
        if (Decimal(proposal.subtotal or 0) != Decimal(pricing.pre_tax_selling_price or 0)
                or Decimal(proposal.total or 0) != Decimal(pricing.customer_total or 0)):
            raise ProposalServiceError(
                "This proposal cannot be issued yet. Its prices were copied before the current pricing "
                "was applied. Create a new proposal from the estimate."
            )


def create_proposal(
    *,
    estimate,
    version,
    template,
    title=None,
    proposal_number=None,
    status="Draft",
    valid_until=None,
    overrides=None,
    organization_id=None,
):
    org_id = acting_organization_id(organization_id)
    estimate = require_organization_estimate(
        estimate,
        organization_id=org_id,
        error_class=ProposalServiceError,
        message="Not found.",
    )
    version = require_organization_estimate_version(
        version,
        organization_id=org_id,
        error_class=ProposalServiceError,
        message="Not found.",
    )
    template = require_organization_owned(
        ProposalTemplate,
        template,
        organization_id=org_id,
        error_class=ProposalServiceError,
        message="Not found.",
    )
    if version.estimate_id != estimate.id:
        raise ProposalServiceError("Version does not belong to this estimate.")
    if status in ISSUE_STATUSES:
        _require_issue_approvals(version)
    if not template.is_active:
        raise ProposalServiceError(
            "Inactive proposal templates cannot be used for new proposals."
        )

    proposal_org_id = estimate.project.organization_id
    proposal_number = (
        proposal_number
        or suggest_next_proposal_number(organization_id=proposal_org_id)
    ).strip()
    if not proposal_number:
        raise ProposalServiceError("Proposal number is required.")
    if Proposal.query.filter_by(
        organization_id=proposal_org_id,
        proposal_number=proposal_number,
    ).first():
        raise ProposalServiceError(
            f'A proposal with number "{proposal_number}" already exists.'
        )

    snapshot = build_proposal_snapshot(estimate, version, template)
    overrides = overrides or {}
    snapshot.update({k: v for k, v in overrides.items() if v is not None})

    title = (title or snapshot["title"] or "").strip()
    if not title:
        raise ProposalServiceError("Proposal title is required.")

    if status not in PROPOSAL_STATUSES:
        raise ProposalServiceError("Select a valid proposal status.")

    proposal = Proposal(
        organization_id=estimate.project.organization_id,
        proposal_number=proposal_number,
        estimate_id=estimate.id,
        estimate_version_id=version.id,
        proposal_template_id=template.id,
        title=title,
        status=status,
        client_name=snapshot["client_name"],
        client_company=snapshot.get("client_company"),
        client_address=snapshot.get("client_address"),
        client_email=snapshot.get("client_email"),
        client_phone=snapshot.get("client_phone"),
        project_name=snapshot["project_name"],
        project_address=snapshot.get("project_address"),
        estimate_number=snapshot["estimate_number"],
        estimate_version_number=snapshot["estimate_version_number"],
        estimate_version_label=snapshot.get("estimate_version_label"),
        subtotal=Decimal(snapshot["subtotal"] or 0),
        overhead_percent=Decimal(snapshot.get("overhead_percent") or 0),
        profit_percent=Decimal(snapshot.get("profit_percent") or 0),
        tax_percent=Decimal(snapshot.get("tax_percent") or 0),
        overhead_amount=Decimal(snapshot["overhead_amount"] or 0),
        profit_amount=Decimal(snapshot["profit_amount"] or 0),
        tax_amount=Decimal(snapshot["tax_amount"] or 0),
        total=Decimal(snapshot["total"] or 0),
        intro_text=snapshot.get("intro_text") or None,
        scope_intro=snapshot.get("scope_intro") or None,
        exclusions=snapshot.get("exclusions") or None,
        clarifications=snapshot.get("clarifications") or None,
        schedule_text=snapshot.get("schedule_text") or None,
        payment_terms=snapshot.get("payment_terms") or None,
        warranty_text=snapshot.get("warranty_text") or None,
        acceptance_text=snapshot.get("acceptance_text") or None,
        show_detailed_pricing=bool(snapshot.get("show_detailed_pricing", True)),
        show_section_totals=bool(snapshot.get("show_section_totals", True)),
        show_allowances=bool(snapshot.get("show_allowances", True)),
        show_tax=bool(snapshot.get("show_tax", True)),
        valid_until=valid_until if valid_until is not None else snapshot.get("valid_until"),
        issued_at=datetime.utcnow() if status == "Issued" else None,
    )
    proposal.scope_snapshot_json = governed_scope_snapshot_json(version)
    db.session.add(proposal)
    db.session.flush()
    snapshot_estimate_version_content(proposal, version)
    try:
        if status in ("Issued", "Accepted"):
            maybe_freeze_proposal_brand_snapshot(proposal, commit=False)
        db.session.commit()
    except BrandProfileServiceError as exc:
        db.session.rollback()
        raise ProposalServiceError(str(exc)) from exc
    return proposal


def update_proposal_line_item(
    line_item,
    *,
    description=None,
    quantity=None,
    unit=None,
    unit_cost=None,
    markup_percent=None,
    notes=None,
):
    proposal = line_item.section.proposal
    ensure_proposal_mutable(proposal)

    if description is not None:
        description = description.strip()
        if not description:
            raise ProposalServiceError("Description is required.")
        line_item.description = description

    if unit is not None:
        unit = unit.strip()
        if not unit:
            raise ProposalServiceError("Unit is required.")
        line_item.unit = unit

    if quantity is not None:
        quantity = _as_decimal(quantity)
        if quantity < 0:
            raise ProposalServiceError("Quantity cannot be negative.")
        line_item.quantity = quantity

    if unit_cost is not None:
        unit_cost = _as_decimal(unit_cost)
        if unit_cost < 0:
            raise ProposalServiceError("Unit cost cannot be negative.")
        line_item.unit_cost = unit_cost

    if markup_percent is not None:
        markup_percent = _as_decimal(markup_percent)
        if markup_percent < 0:
            raise ProposalServiceError("Markup percent cannot be negative.")
        line_item.markup_percent = markup_percent

    if notes is not None:
        line_item.notes = notes.strip() or None

    apply_proposal_line_calculations(line_item)
    recalculate_proposal(proposal)
    db.session.commit()
    return line_item


def update_proposal(proposal, **fields):
    """Update proposal fields. Accepted proposals cannot be mutated.

    Status policy for this milestone:
    - Non-Accepted proposals may transition to any value in PROPOSAL_STATUSES
      (including Accepted) via existing callers.
    - Accepted proposals cannot change status or any other field.
    """
    ensure_proposal_mutable(proposal)

    if "title" in fields:
        title = (fields["title"] or "").strip()
        if not title:
            raise ProposalServiceError("Proposal title is required.")
        proposal.title = title

    if "proposal_number" in fields:
        number = (fields["proposal_number"] or "").strip()
        if not number:
            raise ProposalServiceError("Proposal number is required.")
        duplicate = Proposal.query.filter(
            Proposal.organization_id == proposal.organization_id,
            Proposal.proposal_number == number,
            Proposal.id != proposal.id,
        ).first()
        if duplicate:
            raise ProposalServiceError(
                f'A proposal with number "{number}" already exists.'
            )
        proposal.proposal_number = number

    if "status" in fields:
        status = fields["status"]
        if status not in PROPOSAL_STATUSES:
            raise ProposalServiceError("Select a valid proposal status.")
        if status in ISSUE_STATUSES and proposal.status not in ISSUE_STATUSES:
            _require_issue_approvals(proposal.estimate_version)
            _require_prices_from_current_pricing(proposal)
        if status == "Issued" and proposal.status != "Issued":
            proposal.issued_at = datetime.utcnow()
        proposal.status = status

    if "valid_until" in fields:
        proposal.valid_until = fields["valid_until"]

    if "proposal_template_id" in fields:
        template = db.session.get(ProposalTemplate, fields["proposal_template_id"])
        if template is None:
            raise ProposalServiceError("Proposal template is required.")
        # Allow keeping an inactive template already linked; only block switching
        # to a newly selected inactive template.
        if (
            template.id != proposal.proposal_template_id
            and not template.is_active
        ):
            raise ProposalServiceError(
                "Inactive proposal templates cannot be selected."
            )
        proposal.proposal_template_id = template.id

    text_fields = (
        "client_name",
        "client_company",
        "client_address",
        "client_email",
        "client_phone",
        "project_name",
        "project_address",
        "intro_text",
        "scope_intro",
        "exclusions",
        "clarifications",
        "schedule_text",
        "payment_terms",
        "warranty_text",
        "acceptance_text",
    )
    for field in text_fields:
        if field in fields:
            value = fields[field]
            if field in ("client_name", "project_name"):
                value = (value or "").strip()
                if not value:
                    raise ProposalServiceError(
                        f"{field.replace('_', ' ').title()} is required."
                    )
                setattr(proposal, field, value)
            else:
                setattr(proposal, field, (value or "").strip() or None)

    for field in (
        "show_detailed_pricing",
        "show_section_totals",
        "show_allowances",
        "show_tax",
    ):
        if field in fields:
            setattr(proposal, field, bool(fields[field]))

    try:
        maybe_freeze_proposal_brand_snapshot(proposal, commit=False)
        db.session.commit()
    except BrandProfileServiceError as exc:
        db.session.rollback()
        raise ProposalServiceError(str(exc)) from exc
    return proposal


def update_proposal_status(proposal, status):
    return update_proposal(proposal, status=status)


def get_estimate_and_version(estimate_id, version_id, organization_id=None):
    org_id = organization_id or get_current_organization_id()
    estimate = (
        Estimate.query.join(Estimate.project)
        .filter(Estimate.id == estimate_id, Estimate.project.has(organization_id=org_id))
        .first()
    )
    if estimate is None:
        return None, None
    version = EstimateVersion.query.filter_by(
        id=version_id,
        estimate_id=estimate.id,
    ).first()
    return estimate, version
