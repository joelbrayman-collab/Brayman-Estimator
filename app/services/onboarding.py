"""Ben's First Day: the guided setup checklist (Joel, 21 Oct 2026).

Sixteen steps in the order a contractor sets up and starts using CalibraytAI. Each step links to the real
page that does it. A step is done when the records show it (a client exists, a proposal was made, a crew
member was invited) or when the office marked it done by hand (steps the platform cannot see, such as
setting up the crew's phones). Read-only apart from those marks; never changes business records.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, List, Optional

from app import db
from app.models.onboarding import OrganizationOnboardingStep


class OnboardingError(ValueError):
    pass


@dataclass(frozen=True)
class Step:
    key: str
    title: str
    why: str
    how: str
    endpoint: str
    check: Optional[Callable[[str, object], bool]] = None  # (organization_id, user) -> done from the records
    day: int = 1
    day_title: str = "Day 1: Existing projects, contracts and Change Orders"


def _count(model, **filters) -> int:
    try:
        return model.query.filter_by(**filters).count()
    except Exception:  # a step's check never breaks the checklist
        db.session.rollback()
        return 0


def _brand(org, _user):
    """Done once the brand profile has been saved. Opening the page (or making a proposal) creates version 1
    from the organization record by itself, so only a saved version (2 or later) counts."""
    from app.models.brand_profile import OrganizationBrandProfile

    try:
        return OrganizationBrandProfile.query.filter(OrganizationBrandProfile.organization_id == org,
                                                     OrganizationBrandProfile.version_number > 1).count() > 0
    except Exception:
        db.session.rollback()
        return False


def _pricing(org, _user):
    from app.models.pricing_engine import OrganizationPricingPolicy

    return _count(OrganizationPricingPolicy, organization_id=org) > 0


def _accounting(org, _user):
    from app.models.accounting import EVENT_EXPORT, AccountingEvent

    return _count(AccountingEvent, organization_id=org, kind=EVENT_EXPORT) > 0


def _people(org, _user):
    from app.models.user import UserMembership

    return _count(UserMembership, organization_id=org) > 1


def _hours_policy(org, _user):
    from app.services.banked_hours import onboarding_done

    try:
        return onboarding_done(org)
    except Exception:
        db.session.rollback()
        return False


def _appointments(org, _user):
    from app.models.appointment import CompanyAppointment

    return _count(CompanyAppointment, organization_id=org) > 0


def _feed(org, user):
    from app.models.appointment import CalendarFeedKey

    return user is not None and _count(CalendarFeedKey, organization_id=org, user_id=user.id, revoked_at=None) > 0


def _suppliers(org, _user):
    from app.models.supplier_catalogue import ContractorSupplierAccount

    return _count(ContractorSupplierAccount, organization_id=org) > 0


def _customers(org, _user):
    from app.models import Client, Project

    return _count(Client, organization_id=org) > 0 and _count(Project, organization_id=org) > 0


def _estimate(org, _user):
    from app.models import Estimate

    return _count(Estimate, organization_id=org) > 0


def _proposal(org, _user):
    from app.models import Proposal

    return _count(Proposal, organization_id=org) > 0


def _purchase_order(org, _user):
    from app.models.supplier_portal import SupplierPurchaseOrder

    return _count(SupplierPurchaseOrder, organization_id=org) > 0


def _crew_scheduling(org, _user):
    from app.models.schedule import WorkScheduleAssignment

    try:
        return WorkScheduleAssignment.query.filter(WorkScheduleAssignment.organization_id == org,
                                                   WorkScheduleAssignment.crew_id.isnot(None)).count() > 0
    except Exception:
        db.session.rollback()
        return False


DAY_1 = "Day 1: Existing projects, contracts and Change Orders"
DAY_2 = "Day 2: Scheduling and calendar"
DAY_3 = "Day 3: Employee access and Field operations"
DAY_4 = "Day 4: Purchasing, materials and receipts"
DAY_5 = "Day 5: Project performance and financial management"

STEPS: List[Step] = [
    # -------------------------------------------------------------------------- Day 1: Existing projects, contracts & COs
    Step("sign_in", "Sign in for the first time", "Your own sign-in keeps your work under your name.",
         "You are signed in. Change your password any time with the key button at the top right (Change password). "
         "The same email and password work on both Production and the Training Centre.",
         "auth.change_password", lambda org, user: True, day=1, day_title=DAY_1),
    Step("company", "Set up your company", "Your logo, colours and contact details go on every proposal and contract.",
         "Admin (gear icon, top right) → Company profile: verify company name, logo, colours, address and phone, then "
         "click Save Brand Profile.",
         "settings.brand_profile", _brand, day=1, day_title=DAY_1),
    Step("customers", "Existing customers, active projects and contracts",
         "Bring in active jobs so contracts, Change Orders, schedule and Field work on real records.",
         "Customers → New client, then Projects → + Start New Project for each active job. Preserve original agreed "
         "contract values, existing signed contracts, approved Change Orders and payments; do not backdate signatures.",
         "clients.list_clients", _customers, day=1, day_title=DAY_1),
    Step("estimate", "Review or build an estimate", "Price new work with your costs and the calculators.",
         "Estimator → Start New Estimate (or open a Project → New Estimate): use calculators from More → Calculators "
         "or straight from a work item, approve costing, then apply company pricing and 13 % Ontario HST.",
         "guided.start", _estimate, day=1, day_title=DAY_1),
    Step("proposal", "Proposals, contracts and Change Orders",
         "Issue clean proposals, execute contracts via CaliSIGN, and review Change Orders from office or iPhone.",
         "Once: Admin (gear icon) → Document templates to verify standard Payment Terms, Warranty and Acceptance. "
         "Then on a signed-off estimate → Prepare Proposal → Send; on Project → Contract → Send for signature "
         "(CaliSIGN); and use the iPhone CO review link to edit and send Change Orders.",
         "clients.list_clients", _proposal, day=1, day_title=DAY_1),
    # -------------------------------------------------------------------------- Day 2: Scheduling & calendar
    Step("calendars", "Company and personal calendars", "Appointments and the job schedule in one place.",
         "Calendar → New appointment. Choose Company (everyone in the office sees it) or Personal (only you).",
         "schedule.new_appointment", _appointments, day=2, day_title=DAY_2),
    Step("subscribe", "See it on your phone's calendar", "Your CalibraytAI calendar shows in Apple, Google or Outlook.",
         "Calendar → Outlook · Google · Apple Calendar → Turn on my calendar feed, then add the private link to your "
         "phone's calendar (steps are on that page).",
         "schedule.calendar_feed_settings", _feed, day=2, day_title=DAY_2),
    Step("crew_schedule", "Schedule the crew", "The boys see their assigned work on their iPhones.",
         "Project → Open project work → Add work item. Then Calendar → Set dates and assign a crew. It appears in "
         "Field Today / This week automatically. (Note: automated SMS schedule texts are currently off on Production.)",
         "schedule.company", _crew_scheduling, day=2, day_title=DAY_2),
    # -------------------------------------------------------------------------- Day 3: Employee access & Field operations
    Step("people", "Invite the boys", "Each person gets their own sign-in; Field-only crew never see office pages or money.",
         "Admin (gear icon) → People & Access → Add a person. Tick Field only for crew. Send or text their one-time "
         "set-password link.",
         "people_access.index", _people, day=3, day_title=DAY_3),
    Step("phones", "Set up their iPhones", "Field works on the iPhone like an app and caches Today, Capture and Receipts offline.",
         "On each iPhone: open the sign-in link in Safari, choose a password, then Share → Add to Home Screen "
         "(CalibraytAI icon opens Field). Then open the CalibraytAI address ending in /useful-calculators/ in Safari, "
         "Share → Add to Home Screen, and keep the name Useful Calculators. Capture photos "
         "and Receipts work offline and sync when signal returns; Time and Extra Work require a connection. "
         "(Automated SMS texts are currently off on Production.) Mark done.",
         "people_access.index", day=3, day_title=DAY_3),
    Step("hours_policy", "Hours and banked time", "Your own work-week rules decide regular hours and banked time.",
         "Admin (gear icon) → Hours policy: enter your normal work week (hours), overtime/banked threshold, banked "
         "ratio, whether Shop / Company Work counts, week start day and effective date, then Save hours policy.",
         "payroll_time.hours_policy", _hours_policy, day=3, day_title=DAY_3),
    Step("working_day", "Run a complete working day", "Schedule, field time, photos, deliveries and changes end to end.",
         "Start the morning on Home (Today & What Needs Attention). Crew use Field Today (My Hours, Add Receipt, "
         "Need Materials, Extra Work, Confirm Delivery, Job Update, My Schedule). Approve crew hours under "
         "Time & Money → Approve time and review receipts under Time & Money → Receipts Inbox. Mark done after a full day.",
         "main.dashboard", day=3, day_title=DAY_3),
    # -------------------------------------------------------------------------- Day 4: Purchasing, materials & receipts
    Step("suppliers", "Suppliers and pricing", "Request quotes and send orders to your suppliers.",
         "Purchasing → Suppliers → Add supplier (e.g., BMR). Add supplier contacts who will use the Supplier Hub if needed.",
         "supplier_office.suppliers", _suppliers, day=4, day_title=DAY_4),
    Step("purchase_order", "Purchase orders, deliveries and receipts",
         "Order material linked to the job and verify deliveries and crew receipts.",
         "Purchasing → Orders and deliveries (or Project → Supplier requests): approve a supplier quote → Place order. "
         "Review crew-confirmed deliveries under Purchasing and crew supplier receipts under Time & Money → Receipts Inbox.",
         "supplier_office.deliveries", _purchase_order, day=4, day_title=DAY_4),
    # -------------------------------------------------------------------------- Day 5: Project performance & financials
    Step("finance", "Financial and HST settings", "Your markup and 13 % Ontario HST are used on every estimate and proposal.",
         "Admin (gear icon) → How we price → New pricing draft: set your margin/markup and 13 % HST, then Approve "
         "and Use for this company. Review loaded labour rates under Admin → Labour rates.",
         "pricing_engine.index", _pricing, day=5, day_title=DAY_5),
    Step("accounting", "Project performance and QuickBooks CSV workflow",
         "Compare estimated vs. actual labour hours and export clean CSV records to QuickBooks Online.",
         "Open each active Project → Performance to review estimated vs. actual hours. For QuickBooks: Time & Money → "
         "Accounting → Download CSV (Customers, Invoices, Bills) and import in QuickBooks (Gear → Import data), then "
         "open Accounting → Check QuickBooks. Compare flagged payments with receipts before correcting them. (Live QBO OAuth API, QuickBooks Time auto-sync, and full Living Project P&L "
         "net-profit rollup are still under development — do not rely on them yet.)",
         "accounting.index", _accounting, day=5, day_title=DAY_5),
]
STEP_BY_KEY = {s.key: s for s in STEPS}


def checklist(organization_id: str, user) -> dict:
    marks = {m.step_key: m for m in OrganizationOnboardingStep.query.filter_by(organization_id=organization_id).all()}
    rows = []
    for number, step in enumerate(STEPS, 1):
        auto = bool(step.check and step.check(organization_id, user))
        mark = marks.get(step.key)
        rows.append({"number": number, "step": step, "auto": auto, "mark": mark, "done": auto or mark is not None,
                     "manual": step.check is None})
    done = sum(1 for r in rows if r["done"])
    return {"rows": rows, "done": done, "total": len(rows),
            "next": next((r for r in rows if not r["done"]), None)}


def mark_step(organization_id: str, user, key: str, done: bool) -> None:
    step = STEP_BY_KEY.get(key)
    if step is None:
        raise OnboardingError("Unknown step.")
    existing = OrganizationOnboardingStep.query.filter_by(organization_id=organization_id, step_key=key).first()
    if done and existing is None:
        name = (getattr(user, "display_name", None) or getattr(user, "email", "") or "Unknown")[:150]
        db.session.add(OrganizationOnboardingStep(organization_id=organization_id, step_key=key, done_by_user_id=user.id,
                                                  done_by_name=name, done_at=datetime.utcnow()))
    elif not done and existing is not None:
        db.session.delete(existing)
    db.session.commit()
