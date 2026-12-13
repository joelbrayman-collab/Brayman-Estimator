"""Rich synthetic data for Design Standard V1 visual capture (Directive 002).

Uses real services only — no invented financial math beyond explicit priced lines and
office-entered actuals. Intended for ephemeral capture databases.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from app import db
from app.models import Client, Project
from app.models.pricing_engine import EstimatePricingSnapshot
from app.services import create_estimate
from app.services.direct_cost_actuals import create_direct_cost_actual
from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing
from app.services.estimate_costing import current_costing_snapshot
from app.services.estimates import clone_current_version, lock_version
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID
from app.services.proposals import create_proposal, create_proposal_template, update_proposal_status
from app.services.schedule import create_schedule_item
from app.services.work_structure import add_project_element, ensure_baseline_work_catalog
from tests.proposal_issue_support import approve_costing, make_issuable


class CaptureSeed:
    """Handles populated for capture screenshots."""

    def __init__(self) -> None:
        self.org_id = DEFAULT_ORGANIZATION_ID
        self.today = local_today()
        self.showcase: Project | None = None
        self.estimate_id: int | None = None
        self.version_id: int | None = None
        self.proposal_id: int | None = None

    def run(self) -> dict[str, int]:
        ensure_baseline_work_catalog()
        self._extra_register_projects()
        self._showcase_project()
        assert self.showcase is not None
        return {
            "project_id": self.showcase.id,
            "estimate_id": self.estimate_id,
            "version_id": self.version_id,
            "proposal_id": self.proposal_id,
        }

    def _extra_register_projects(self) -> None:
        rows = (
            ("Maple Ridge Custom Home", "2026-0042", "Active", "Maple Client Co"),
            ("Lakeside Reno", "2026-0038", "Estimating", None),
            ("Heritage Barn Conversion", "2025-0110", "Closed", "Heritage Client"),
        )
        for name, number, status, company in rows:
            incomplete = company is None
            client = Client(
                name=f"{name} Client",
                company=company or f"{name} Client",
                organization_id=self.org_id,
                email=None if incomplete else "client@example.invalid",
                phone=None if incomplete else "613-555-0199",
                address=None if incomplete else "42 Example Ave",
            )
            db.session.add(client)
            db.session.flush()
            project = Project(
                name=name,
                client_id=client.id,
                organization_id=self.org_id,
                status=status,
                project_number=number,
                address="88 Demo Lane, Ottawa, ON",
            )
            db.session.add(project)

        # Attention on Company Home: incomplete customer record (existing needs_attention provider).
        attention_client = Client(
            name="Riverview Properties",
            company="Riverview Properties Ltd.",
            organization_id=self.org_id,
            email="riverview@example.invalid",
        )
        db.session.add(attention_client)
        db.session.flush()
        db.session.add(
            Project(
                name="Riverview Addition",
                client_id=attention_client.id,
                organization_id=self.org_id,
                status="Estimating",
                project_number="2026-0044",
                address="12 River Rd",
            )
        )
        db.session.commit()

    def _showcase_project(self) -> None:
        client = Client(
            name="Oak Street Client",
            company="Oak Street Holdings",
            organization_id=self.org_id,
            email="oak@example.invalid",
            phone="613-555-0100",
            address="1 Synthetic Road, Ottawa, ON",
        )
        db.session.add(client)
        db.session.flush()
        project = Project(
            name="Synthetic Oak Street",
            client_id=client.id,
            organization_id=self.org_id,
            status="Active",
            project_number="2026-0050",
            address="250 Oak Street, Ottawa, ON",
        )
        db.session.add(project)
        db.session.commit()
        self.showcase = project

        element = add_project_element(
            project_id=project.id,
            display_name="Main build",
            organization_id=self.org_id,
        )
        create_schedule_item(
            project_id=project.id,
            project_work_element_id=element.id,
            scheduled_start=self.today,
            scheduled_end=self.today + timedelta(days=5),
            organization_id=self.org_id,
        )

        tpl = create_proposal_template(
            organization_id=self.org_id,
            name="Synthetic Template",
            company_name="Brayman Construction",
            company_address="1 Synthetic Road",
            company_phone="613-555-0100",
            company_email="s@example.invalid",
            company_website="https://example.invalid",
            logo_path="branding/brayman-construction-logo.png",
            primary_color="#35383C",
            accent_color="#C49A42",
            is_default=True,
            is_active=True,
        )

        estimate = create_estimate(
            project_id=project.id,
            estimate_number="EST-2026-0001",
            title="Synthetic Estimate",
            organization_id=self.org_id,
        )
        version = estimate.current_version
        sec = create_section(version, name="0100 Contracting")
        for d, q, u, uc in (
            ("Mobilization and site setup", 1, "ls", 1800),
            ("Framing labour", 48, "hr", 62.5),
            ("Finish carpentry", 24, "hr", 68),
        ):
            add_manual_line(
                sec,
                line_type="Custom",
                description=d,
                quantity=q,
                unit=u,
                unit_cost=uc,
                markup_percent=0,
            )
        sec2 = create_section(version, name="0200 Goods")
        for d, q, u, uc in (
            ("Lumber package", 1, "ls", 4200),
            ("Windows and doors allowance", 1, "ls", 5600),
        ):
            add_manual_line(
                sec2,
                line_type="Custom",
                description=d,
                quantity=q,
                unit=u,
                unit_cost=uc,
                markup_percent=0,
            )
        update_version_pricing(version, overhead_percent=10, profit_percent=10, tax_percent=13)
        approve_costing(version)
        lock_version(version)
        db.session.refresh(version)
        self._pricing_snapshot(version, direct_cost="18500.00", selling="24800.00")
        make_issuable(version)
        accepted = create_proposal(
            estimate=estimate,
            version=version,
            template=tpl,
            status="Draft",
            title="Accepted baseline proposal",
            organization_id=self.org_id,
        )
        update_proposal_status(accepted, "Accepted")

        clone = clone_current_version(estimate, version_label="Revision 2")
        working = clone
        sec3 = create_section(working, name="0300 Subcontract")
        add_manual_line(
            sec3,
            line_type="Custom",
            description="Electrical rough-in",
            quantity=1,
            unit="ls",
            unit_cost=3200,
            markup_percent=0,
        )
        update_version_pricing(working, overhead_percent=10, profit_percent=10, tax_percent=13)
        make_issuable(working)
        draft = create_proposal(
            estimate=estimate,
            version=working,
            template=tpl,
            title="Synthetic Proposal",
            status="Draft",
            proposal_number=None,
            valid_until=date(2026, 12, 31),
            organization_id=self.org_id,
        )

        create_direct_cost_actual(
            project,
            cost_class="labour",
            amount="4200.00",
            incurred_on=self.today - timedelta(days=14),
            note="Framing to date",
            actor_display_name="Capture Seed",
            organization_id=self.org_id,
        )
        create_direct_cost_actual(
            project,
            cost_class="material",
            amount="3800.00",
            incurred_on=self.today - timedelta(days=7),
            note="Lumber delivery",
            actor_display_name="Capture Seed",
            organization_id=self.org_id,
        )
        create_direct_cost_actual(
            project,
            cost_class="subcontract",
            amount="1200.00",
            incurred_on=self.today - timedelta(days=3),
            note="Temp power",
            actor_display_name="Capture Seed",
            organization_id=self.org_id,
        )

        db.session.commit()
        self.estimate_id = estimate.id
        self.version_id = working.id
        self.proposal_id = draft.id

    def _pricing_snapshot(self, version, *, direct_cost: str, selling: str, tax_amount: str = "3224.00") -> None:
        snapshot = EstimatePricingSnapshot(
            organization_id=self.org_id,
            estimate_version_id=version.id,
            method="TRUE_GROSS_MARGIN",
            costing_snapshot_id=getattr(current_costing_snapshot(version), "id", None),
            resolution_source="policy",
            requires_review=False,
            direct_cost_basis=Decimal(direct_cost),
            contingency_visibility="UNSPECIFIED",
            overhead_treatment="UNSPECIFIED",
            profit_treatment="UNSPECIFIED",
            pre_tax_selling_price=Decimal(selling),
            tax_amount=Decimal(tax_amount),
            tax_percent=Decimal("13"),
            customer_total=Decimal(selling) + Decimal(tax_amount),
            created_by="Capture Seed",
        )
        db.session.add(snapshot)
        db.session.commit()


def seed_reference_six_capture() -> dict[str, int]:
    return CaptureSeed().run()