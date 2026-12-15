"""Per-estimate proposal scope/exclusions/clarifications, 30-day validity,
DRAFT WORDING/[__] issue guard, and bundled approved logo fallback."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import create_app, db
from app.models.client import Client
from app.models.estimate import Estimate, EstimateLineItem, EstimateSection, EstimateVersion
from app.models.project import Project
from app.services.brand_logo_storage import get_brand_logo_root, store_logo_bytes
from app.services.brand_profile import (
    brand_logo_filesystem_path,
    ensure_current_brand_profile,
    get_proposal_brand_render_context,
    save_brand_profile,
)
from app.services.internal_approval import InternalApprovalError, freeze_customer_estimate
from app.services.organizations import DEFAULT_ORGANIZATION_ID
from app.services.proposal_acceptance import proposal_send_blockers
from app.services.proposals import (
    DEFAULT_PROPOSAL_VALIDITY_DAYS,
    build_proposal_snapshot,
    create_proposal,
    create_proposal_template,
    proposal_draft_wording_blockers,
)
from tests.auth_fixtures import ensure_office_user


JOEL_PAYMENT_TERMS = (
    "Payment shall be made in accordance with the following schedule:\n"
    "• 25% deposit upon acceptance of the estimate.\n"
    "• 25% upon project commencement.\n"
    "• 25% upon substantial completion.\n"
    "• 25% upon final completion.\n\n"
    "Payments may subject to applicable statutory holdback requirements."
)

JOEL_WARRANTY = (
    "Brayman Construction provides a one-year warranty on materials supplied and workmanship "
    "performed by the company, commencing on the date of substantial completion.\n\n"
    "This warranty covers defects in materials and workmanship but excludes normal wear and tear, "
    "improper use, inadequate maintenance, alterations by others, accidental damage, and damage "
    "resulting from events or circumstances beyond the contractor’s control.\n\n"
    "Any applicable manufacturer warranties shall also be extended to the customer in accordance "
    "with the manufacturer's terms and conditions.\n"
    "This warranty does not limit any rights or protections provided under applicable law."
)

JOEL_ACCEPTANCE = (
    "Upon acceptance of this estimate, Brayman Construction may order materials, "
    "including any with lead times. A Construction Contract will follow."
)


@pytest.fixture
def app(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "WTF_CSRF_ENABLED": False,
            "BRAND_LOGO_ROOT": str(tmp_path / "brand_logos"),
        }
    )
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def _create_hotston_estimate(app):
    client = Client(
        organization_id=DEFAULT_ORGANIZATION_ID,
        name="Matt Hotston",
        email="hotston@example.com",
        address="100 River Rd, Ottawa, ON",
    )
    db.session.add(client)
    db.session.flush()

    project = Project(
        organization_id=DEFAULT_ORGANIZATION_ID,
        client_id=client.id,
        project_number="BC-2026-0007",
        name="Hotston – Hardwood Flooring Install (Labour Only)",
        description=(
            "Labour only to install the supplied hardwood flooring, per TGN Design A2 "
            "(Main Floor and Loft), project 2025-003, rev 1 dated July 24/26. "
            "Homeowner: Matt Hotston. Client contact: Nicole Brown, Brown & Co."
        ),
        status="Lead",
    )
    db.session.add(project)
    db.session.flush()

    estimate = Estimate(
        organization_id=DEFAULT_ORGANIZATION_ID,
        project_id=project.id,
        estimate_number="EST-2026-0024",
        title="Hotston – Hardwood Flooring Install (Labour Only) — guided estimate",
        status="Draft",
    )
    db.session.add(estimate)
    db.session.flush()

    version = EstimateVersion(
        estimate_id=estimate.id,
        version_number=1,
        version_label="Initial Estimate",
        status="Draft",
        subtotal=Decimal("18601.47"),
        tax_percent=Decimal("13"),
        total=Decimal("21019.66"),
    )
    db.session.add(version)
    db.session.flush()
    estimate.current_version_id = version.id

    section = EstimateSection(
        estimate_version_id=version.id,
        name="Flooring",
        description="Floor area, boxes and the room perimeter for trim.",
        sort_order=10,
        subtotal=Decimal("18601.47"),
    )
    db.session.add(section)
    db.session.flush()

    lines = [
        ("LAB-GE-74-1", "Labour — Prep: grind concrete and level main floor (4 men, 1 day)",
         "Company labour rate 75.0000 per hour (standard 2, version 2). Hours entered by Joel Brayman (manual entry: no calculator covers it)."),
        ("LAB-GE-74-2", "Labour — Install hardwood, main floor on concrete, glue-down (4 men, 2 days)",
         "Company labour rate 75.0000 per hour (standard 2, version 2). Hours entered by Joel Brayman (manual entry: no calculator covers it)."),
        ("LAB-GE-74-3", "Labour — Install hardwood, loft, glue and staple (4 men, 1 day)",
         "Company labour rate 75.0000 per hour (standard 2, version 2). Hours entered by Joel Brayman (manual entry: no calculator covers it)."),
        ("GE-MATERIAL", "Flooring adhesive, BMR Winchester, $175 per tub covers 210 sq ft (2,252 sq ft + 10% waste)",
         "Manual entry by Joel Brayman: no CalibraytAI calculator covers this cost."),
        ("GE-PASSTHROUGH", "Vehicle travel - 1 crew cab truck, Kemptville to job site, 4 round trips x 264 km at 2026 CRA rate $0.73/km",
         None),
        ("GE-STAPLES", "Flooring staples, loft only, $52 per 1,000-pack (802 sq ft x 8 staples/sq ft + 10% waste = about 7,060)",
         None),
        ("GE-LEVELLER", "Floor leveller, main floor concrete prep, $40 per bag (estimated 10 bags)",
         None),
        ("LAB-GE-74-4", "Labour — Paid travel time, Kemptville to site and back (4 men, 4 round trips x 4 h)",
         None),
    ]
    for idx, (code, desc, note) in enumerate(lines):
        db.session.add(
            EstimateLineItem(
                estimate_section_id=section.id,
                line_type="Custom",
                code=code,
                description=desc,
                quantity=Decimal("1"),
                unit="ls",
                unit_cost=Decimal("100"),
                sell_price=Decimal("100"),
                notes=note,
                sort_order=idx,
            )
        )
    db.session.commit()
    return estimate, version


def test_hotston_proposal_generates_per_estimate_scope_without_template_or_costing_leaks(app):
    estimate, version = _create_hotston_estimate(app)
    template = create_proposal_template(
        name="Brayman Standard Template",
        default_intro_text="ALLEN JACQUES INTRO MUST NEVER APPEAR",
        default_scope_intro="structural framing and floor/loft system; garage doors and openers",
        default_exclusions="Thickened-edge slab/foundation and concrete work (priced separately).",
        default_clarifications="deteriorated or rotten roof deck or sheathing",
        default_schedule_text="JOB SPECIFIC SCHEDULE MUST NOT BE COPIED",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        is_default=True,
        is_active=True,
    )

    snapshot = build_proposal_snapshot(estimate, version, template)

    # Template job-specific fields are never copied
    assert snapshot["intro_text"] is None
    assert snapshot["schedule_text"] is None
    combined = "\n".join(
        snapshot.get(k) or "" for k in ("scope_intro", "exclusions", "clarifications")
    )
    for forbidden in (
        "ALLEN JACQUES",
        "garage doors",
        "Thickened-edge slab",
        "rotten roof deck",
        "$175",
        "BMR Winchester",
        "$52",
        "$40",
        "$0.73",
        "4 men",
        "Company labour rate",
        "Manual entry by Joel Brayman",
        "Vehicle travel",
        "Paid travel time",
        "Homeowner:",
        "Client contact:",
    ):
        assert forbidden not in combined, f"Leaked forbidden string: {forbidden}"

    # Required Hotston customer-facing scope, exclusions, and clarifications
    assert "Labour only to install the supplied hardwood flooring" in snapshot["scope_intro"]
    assert "Prep: grind concrete and level main floor (1 day)" in snapshot["scope_intro"]
    assert "Install hardwood, main floor on concrete, glue-down" in snapshot["scope_intro"]
    assert "Install hardwood, loft, glue and staple" in snapshot["scope_intro"]
    assert "Flooring adhesive" in snapshot["scope_intro"]
    assert "Flooring staples, loft only" in snapshot["scope_intro"]
    assert "Floor leveller, main floor concrete prep" in snapshot["scope_intro"]
    assert "client-supplied" in (snapshot["exclusions"] or "").lower()
    assert "1 day" in (snapshot["clarifications"] or "").lower()

    # Standard company terms come from template; valid_until defaults to 30 days
    assert snapshot["payment_terms"] == JOEL_PAYMENT_TERMS
    assert snapshot["warranty_text"] == JOEL_WARRANTY
    assert snapshot["acceptance_text"] == JOEL_ACCEPTANCE
    assert snapshot["valid_until"] == date.today() + timedelta(days=DEFAULT_PROPOSAL_VALIDITY_DAYS)

    proposal = create_proposal(estimate=estimate, version=version, template=template)
    assert proposal.valid_until == date.today() + timedelta(days=30)
    assert proposal_draft_wording_blockers(proposal) == []


def test_draft_wording_and_blanks_block_send_and_freeze(app):
    estimate, version = _create_hotston_estimate(app)
    template = create_proposal_template(
        name="Draft Template",
        default_payment_terms="DRAFT WORDING - deposit of [__]% on signing.",
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        is_default=True,
        is_active=True,
    )
    proposal = create_proposal(
        estimate=estimate, version=version, template=template, status="Ready"
    )

    send_blockers = proposal_send_blockers(proposal)
    assert any("draft wording" in b.lower() for b in send_blockers)

    user = ensure_office_user()
    with pytest.raises(InternalApprovalError, match="(?i)draft wording"):
        freeze_customer_estimate(proposal, user=user)


def test_bundled_approved_logo_fallback_when_private_disk_is_empty(app, client):
    estimate, version = _create_hotston_estimate(app)
    template = create_proposal_template(
        name="Brayman Standard Template",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        is_default=True,
        is_active=True,
    )
    proposal = create_proposal(estimate=estimate, version=version, template=template)

    profile = ensure_current_brand_profile(DEFAULT_ORGANIZATION_ID, commit=True)
    stored = (
        get_brand_logo_root()
        / DEFAULT_ORGANIZATION_ID
        / f"{profile.logo_sha256}{profile.logo_extension}"
    )
    if stored.exists():
        stored.unlink()
    assert not stored.exists()

    ctx = get_proposal_brand_render_context(proposal)
    fallback_path = brand_logo_filesystem_path(ctx)
    assert fallback_path is not None
    assert fallback_path.is_file()
    assert fallback_path.name == "brayman-construction-logo.png"

    logo_resp = client.get(f"/proposals/{proposal.id}/brand-logo")
    assert logo_resp.status_code == 200
    assert logo_resp.mimetype == "image/png"

    preview_resp = client.get(f"/proposals/{proposal.id}/preview")
    assert preview_resp.status_code == 200
    assert f"/proposals/{proposal.id}/brand-logo".encode() in preview_resp.data

    # An uploaded contractor logo always takes precedence over the bundled fallback
    png_1x1 = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc`\x00\x01"
        b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    save_brand_profile(
        DEFAULT_ORGANIZATION_ID,
        legal_name=profile.legal_name,
        customer_facing_name=profile.customer_facing_name,
        address=profile.address,
        logo_bytes=png_1x1,
        logo_filename="custom-upload.png",
        commit=True,
    )
    ctx_uploaded = get_proposal_brand_render_context(proposal)
    uploaded_path = brand_logo_filesystem_path(ctx_uploaded)
    assert uploaded_path is not None
    assert uploaded_path != fallback_path
    assert uploaded_path.read_bytes() == png_1x1


def test_template_form_omits_job_specific_scope_fields(client):
    resp = client.get("/proposal-templates/new")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert 'name="default_payment_terms"' in html
    assert 'name="default_warranty_text"' in html
    assert 'name="default_acceptance_text"' in html
    for removed in (
        'name="default_intro_text"',
        'name="default_scope_intro"',
        'name="default_exclusions"',
        'name="default_clarifications"',
        'name="default_schedule_text"',
    ):
        assert removed not in html


def test_unrelated_client_supplied_item_does_not_exclude_priced_flooring(app):
    client_rec = Client(
        organization_id=DEFAULT_ORGANIZATION_ID,
        name="Alex Smith",
        email="alex@example.com",
    )
    db.session.add(client_rec)
    db.session.flush()
    project = Project(
        organization_id=DEFAULT_ORGANIZATION_ID,
        client_id=client_rec.id,
        name="Main Floor Renovation",
        description=(
            "Kitchen and living room renovation including hardwood flooring "
            "and installation of client-supplied light fixtures."
        ),
        status="Estimating",
    )
    db.session.add(project)
    db.session.flush()
    estimate = Estimate(
        organization_id=DEFAULT_ORGANIZATION_ID,
        project_id=project.id,
        estimate_number="EST-2026-0099",
        title="Main Floor Renovation",
    )
    db.session.add(estimate)
    db.session.flush()
    version = EstimateVersion(
        estimate_id=estimate.id,
        version_number=1,
        version_label="Initial Estimate",
        status="Draft",
    )
    db.session.add(version)
    db.session.flush()
    section = EstimateSection(
        estimate_version_id=version.id,
        sort_order=1,
        name="Flooring",
    )
    db.session.add(section)
    db.session.flush()
    db.session.add(
        EstimateLineItem(
            estimate_section_id=section.id,
            sort_order=1,
            line_type="Material",
            description="Hardwood flooring supply",
            quantity=Decimal("1000"),
            unit="sqft",
            unit_cost=Decimal("8.00"),
            extended_cost=Decimal("8000.00"),
            sell_price=Decimal("10000.00"),
        )
    )
    db.session.commit()

    template = create_proposal_template(
        name="Standard Terms",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        is_default=True,
        is_active=True,
    )
    snapshot = build_proposal_snapshot(estimate, version, template)
    exclusions = snapshot["exclusions"] or ""
    assert "Supply of flooring materials" not in exclusions
    assert "Supply of client-supplied materials." in exclusions

    # "contractor-supplied flooring" must never trigger a client-supplied flooring exclusion
    project.description = "Install contractor-supplied flooring throughout foyer."
    section.line_items[0].description = "Porcelain tile"
    db.session.commit()
    snapshot_contractor = build_proposal_snapshot(estimate, version, template)
    assert "Supply of flooring materials" not in (snapshot_contractor["exclusions"] or "")


def test_draft_wording_guard_checks_title_and_visible_line_items(app):
    estimate, version = _create_hotston_estimate(app)
    template = create_proposal_template(
        name="Clean Template",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        is_default=True,
        is_active=True,
    )
    proposal = create_proposal(
        estimate=estimate,
        version=version,
        template=template,
        title="Hotston DRAFT WORDING Proposal",
        status="Ready",
    )
    blockers = proposal_send_blockers(proposal)
    assert any("Title" in b for b in blockers)

    proposal.title = "Hotston Hardwood Proposal"
    proposal.sections[0].line_items[0].description = "Install [__] hardwood"
    db.session.commit()

    blockers_line = proposal_send_blockers(proposal)
    assert any("Line items" in b for b in blockers_line)

    # Office-only costing notes are never shown to customers and must not block release
    proposal.sections[0].line_items[0].description = "Install hardwood"
    proposal.sections[0].line_items[0].notes = "Labour rate: $[__]/hr (internal)"
    db.session.commit()
    blockers_office = proposal_send_blockers(proposal)
    assert not any("Line items" in b for b in blockers_office)


def test_clearing_generated_wording_on_create_form_persists_blank(app, client):
    from app.models.proposal import Proposal

    estimate, version = _create_hotston_estimate(app)
    template = create_proposal_template(
        name="Clean Template",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        is_default=True,
        is_active=True,
    )
    resp = client.post(
        f"/estimates/{estimate.id}/versions/{version.id}/proposals/new",
        data={
            "proposal_template_id": str(template.id),
            "title": "Hotston Custom Proposal",
            "proposal_number": "PROP-2026-0099",
            "status": "Draft",
            "valid_until": (date.today() + timedelta(days=30)).isoformat(),
            "client_name": "Nicole Brown",
            "client_company": "Brown & Co.",
            "client_address": "",
            "client_email": "nicole@brown.example",
            "client_phone": "",
            "project_name": estimate.project.name,
            "project_address": "",
            "intro_text": "",
            "scope_intro": "Custom scope only.",
            "exclusions": "",
            "clarifications": "",
            "schedule_text": "",
            "payment_terms": "",
            "warranty_text": "",
            "acceptance_text": "",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    saved = Proposal.query.filter_by(proposal_number="PROP-2026-0099").first()
    assert saved is not None
    assert saved.scope_intro == "Custom scope only."
    assert saved.exclusions is None
    assert saved.clarifications is None
    # Blank standard-term inputs still inherit the selected template's standard terms
    assert saved.payment_terms == JOEL_PAYMENT_TERMS
    assert saved.warranty_text == JOEL_WARRANTY
    assert saved.acceptance_text == JOEL_ACCEPTANCE


def test_hidden_allowances_are_omitted_from_generated_proposal_wording(app):
    estimate, version = _create_hotston_estimate(app)
    db.session.add(
        EstimateLineItem(
            estimate_section_id=version.sections[0].id,
            sort_order=99,
            line_type="Allowance",
            description="Transition strip allowance",
            quantity=Decimal("1"),
            unit="ea",
            unit_cost=Decimal("500.00"),
            extended_cost=Decimal("500.00"),
            sell_price=Decimal("600.00"),
            notes="Owner to select transition profiles before install.",
        )
    )
    db.session.commit()

    hidden_tpl = create_proposal_template(
        name="No Allowances Template",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        show_allowances=False,
        is_default=True,
        is_active=True,
    )
    hidden_snap = build_proposal_snapshot(estimate, version, hidden_tpl)
    assert "Transition strip allowance" not in (hidden_snap["scope_intro"] or "")
    assert "Owner to select transition profiles" not in (hidden_snap["clarifications"] or "")
    assert "Allowance items are subject to final selection" not in (
        hidden_snap["clarifications"] or ""
    )

    shown_tpl = create_proposal_template(
        name="Show Allowances Template",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        show_allowances=True,
        is_default=False,
        is_active=True,
    )
    shown_snap = build_proposal_snapshot(estimate, version, shown_tpl)
    assert "Transition strip allowance" in (shown_snap["scope_intro"] or "")
    assert "Owner to select transition profiles" in (shown_snap["clarifications"] or "")
    assert "Allowance items are subject to final selection" in (
        shown_snap["clarifications"] or ""
    )


def test_detailed_pricing_preview_and_pdf_sanitize_line_descriptions_and_hide_travel(
    app, client
):
    from io import BytesIO
    from pypdf import PdfReader

    estimate, version = _create_hotston_estimate(app)
    template = create_proposal_template(
        name="Detailed Pricing Template",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        show_detailed_pricing=True,
        show_section_totals=True,
        is_default=True,
        is_active=True,
    )
    proposal = create_proposal(estimate=estimate, version=version, template=template)

    preview_html = client.get(f"/proposals/{proposal.id}/preview").get_data(as_text=True)
    pdf_bytes = client.get(f"/proposals/{proposal.id}/pdf").data
    pdf_text = "\n".join(
        page.extract_text() or "" for page in PdfReader(BytesIO(pdf_bytes)).pages
    )

    for surface_name, text in (("preview", preview_html), ("pdf", pdf_text)):
        assert "Flooring adhesive" in text, surface_name
        assert "Prep: grind concrete and level main floor (1 day)" in text, surface_name
        for forbidden in (
            "BMR Winchester",
            "$175",
            "0.73",
            "4 men",
            "waste",
            "Vehicle travel",
            "Paid travel time",
        ):
            assert forbidden.lower() not in text.lower(), (surface_name, forbidden)


def test_toggling_show_allowances_on_create_form_syncs_untouched_wording(app, client):
    from app.models.proposal import Proposal

    estimate, version = _create_hotston_estimate(app)
    db.session.add(
        EstimateLineItem(
            estimate_section_id=version.sections[0].id,
            sort_order=99,
            line_type="Allowance",
            description="Custom stair nosing allowance",
            quantity=Decimal("1"),
            unit="ea",
            unit_cost=Decimal("400.00"),
            extended_cost=Decimal("400.00"),
            sell_price=Decimal("480.00"),
            notes="Owner to confirm stair nosing profile.",
        )
    )
    db.session.commit()

    # Case 1: Template defaults show_allowances=True; user unchecks it without editing wording
    tpl_on = create_proposal_template(
        name="Allowances On Template",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        show_allowances=True,
        is_default=True,
        is_active=True,
    )
    initial_snap = build_proposal_snapshot(estimate, version, tpl_on)
    assert "Custom stair nosing allowance" in (initial_snap["scope_intro"] or "")

    resp_off = client.post(
        f"/estimates/{estimate.id}/versions/{version.id}/proposals/new",
        data={
            "proposal_template_id": str(tpl_on.id),
            "title": "Allowances Toggled Off",
            "proposal_number": "PROP-2026-0201",
            "status": "Draft",
            "valid_until": (date.today() + timedelta(days=30)).isoformat(),
            "client_name": "Nicole Brown",
            "client_company": "Brown & Co.",
            "project_name": estimate.project.name,
            "intro_text": "",
            "scope_intro": initial_snap["scope_intro"] or "",
            "exclusions": initial_snap["exclusions"] or "",
            "clarifications": initial_snap["clarifications"] or "",
            "schedule_text": "",
            "payment_terms": JOEL_PAYMENT_TERMS,
            "warranty_text": JOEL_WARRANTY,
            "acceptance_text": JOEL_ACCEPTANCE,
            # show_allowances intentionally omitted (unchecked)
        },
        follow_redirects=False,
    )
    assert resp_off.status_code == 302
    saved_off = Proposal.query.filter_by(proposal_number="PROP-2026-0201").one()
    assert saved_off.show_allowances is False
    assert "Custom stair nosing allowance" not in (saved_off.scope_intro or "")
    assert "Owner to confirm stair nosing profile" not in (saved_off.clarifications or "")
    assert "Allowance items are subject to final selection" not in (
        saved_off.clarifications or ""
    )

    # Case 2: Template defaults show_allowances=False; user checks it without editing wording
    tpl_off = create_proposal_template(
        name="Allowances Off Template",
        default_payment_terms=JOEL_PAYMENT_TERMS,
        default_warranty_text=JOEL_WARRANTY,
        default_acceptance_text=JOEL_ACCEPTANCE,
        show_allowances=False,
        is_default=False,
        is_active=True,
    )
    initial_off_snap = build_proposal_snapshot(estimate, version, tpl_off)
    assert "Custom stair nosing allowance" not in (initial_off_snap["scope_intro"] or "")

    resp_on = client.post(
        f"/estimates/{estimate.id}/versions/{version.id}/proposals/new",
        data={
            "proposal_template_id": str(tpl_off.id),
            "title": "Allowances Toggled On",
            "proposal_number": "PROP-2026-0202",
            "status": "Draft",
            "valid_until": (date.today() + timedelta(days=30)).isoformat(),
            "client_name": "Nicole Brown",
            "client_company": "Brown & Co.",
            "project_name": estimate.project.name,
            "intro_text": "",
            "scope_intro": initial_off_snap["scope_intro"] or "",
            "exclusions": initial_off_snap["exclusions"] or "",
            "clarifications": initial_off_snap["clarifications"] or "",
            "schedule_text": "",
            "payment_terms": JOEL_PAYMENT_TERMS,
            "warranty_text": JOEL_WARRANTY,
            "acceptance_text": JOEL_ACCEPTANCE,
            "show_allowances": "on",
        },
        follow_redirects=False,
    )
    assert resp_on.status_code == 302
    saved_on = Proposal.query.filter_by(proposal_number="PROP-2026-0202").one()
    assert saved_on.show_allowances is True
    assert "Custom stair nosing allowance" in (saved_on.scope_intro or "")
    assert "Owner to confirm stair nosing profile" in (saved_on.clarifications or "")
    assert "Allowance items are subject to final selection" in (
        saved_on.clarifications or ""
    )
