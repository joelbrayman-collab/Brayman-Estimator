"""Repeatable SYNTHETIC set-up for the V2 field test (no live data, no sends, no services).

    python scripts/v2_field_test_seed.py /tmp/v2-field-test.db
    FLASK_APP=app:create_app ... or: python scripts/v2_field_test_seed.py --serve /tmp/v2-field-test.db

Creates a brand-new local SQLite database (it refuses a file that already exists and anything that is not a local file), fills
it with one company, an office owner, a field technician with a dated 2026 labour rate, a customer with a contact and site, a
sent quick quote (review link printed), a call in progress for the technician, and a closed job with a warranty. Prints the
sign-ins and every entry point. Email stays CAPTURED (never sent). Run it again with a new file name for a fresh set.
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

OFFICE = ("office@synthetic.test", "Synthetic-Office-1!")
TECH = ("tech@synthetic.test", "Synthetic-Tech-1!")


def build(path: str):
    out = _build(path)
    _stamp(path)
    return out


def _build(path: str):
    from app import create_app, db

    if os.path.exists(path):
        raise SystemExit(f"{path} already exists. Pick a new file name; this never touches an existing database.")
    app = create_app({"TESTING": True, "CALIBRAYTAI_HOSTED": "0", "SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}",
                      "SECRET_KEY": "synthetic-field-test", "TRAINING_ENVIRONMENT": True, "PILOT_UI_ENABLED": True})
    with app.app_context():
        db.create_all()
        from app.models import Client, Project
        from app.models.company_admin import ClientContact, ClientLocation
        from app.services import quick_quotes as qq, service_work_orders as sw, warranty as W
        from app.services.employee_rates import link_person_to_user
        from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG, ensure_default_organization
        from app.services.instance_authority import set_instance_owner
        from app.models.user import UserMembership
        from tests.auth_fixtures import create_membership, create_user
        from tests.test_fg042_m1_employee_link_dated_rate import _person, _profile

        ensure_default_organization()
        office = create_user(email=OFFICE[0], password=OFFICE[1], display_name="Synthetic Office", is_active=True)
        create_membership(office, ORG, is_active=True)
        db.session.commit()
        set_instance_owner(ORG, UserMembership.query.filter_by(user_id=office.id, organization_id=ORG).one().id, office)
        tech = create_user(email=TECH[0], password=TECH[1], display_name="Synthetic Tech", is_active=True)
        tech_membership = create_membership(tech, ORG, is_active=True)
        db.session.commit()
        # The technician is a FIELD_ONLY member, as a real crew login is: Field pages and their own password page only.
        from app.services.access_domains import set_field_only
        assert set_field_only(tech_membership, True, office) is True
        person = _person(office, name="Synthetic Tech")
        from app.services.local_time import local_today
        year = local_today().year
        _profile(person, office, 26, year=year, effective_from=local_today().replace(month=1, day=1))
        link_person_to_user(ORG, person.id, tech.id, actor=office)

        client = Client(organization_id=ORG, name="Synthetic Dental", email="customer@synthetic.test")
        db.session.add(client)
        db.session.flush()
        site = ClientLocation(organization_id=ORG, client_id=client.id, label="Main clinic", is_service=True)
        db.session.add(site)
        db.session.flush()
        contact = ClientContact(organization_id=ORG, client_id=client.id, name="Dr. Synthetic", email="customer@synthetic.test")
        db.session.add(contact)
        db.session.commit()

        quote = qq.create(ORG, user=office, client_id=client.id, location_id=site.id, contact_id=contact.id,
                          summary="Replace two outlets", tax_percent="13", submission_token="seed-quote",
                          lines=[{"description": "Replace outlet", "quantity": "2", "unit_price": "75"},
                                 {"description": "Service call", "quantity": "1", "unit_price": "300"}])
        sent = qq.send_to_customer(ORG, quote.id, user=office, base_url="http://localhost:5000")
        call = sw.create(ORG, user=office, client_id=client.id, location_id=site.id, contact_id=contact.id,
                         summary="No heat in the clinic", assign_to=tech.id, start=datetime.utcnow(), submission_token="seed-call")
        sw.technician_advance(ORG, call.id, user=tech, to_status="IN_PROGRESS")
        job = Project(organization_id=ORG, name="Synthetic clinic fit-out", client_id=client.id, client_location_id=site.id)
        db.session.add(job)
        db.session.commit()
        from app.services.project_operating_lifecycle import close_project
        close_project(job, office)
        W.add_warranty(ORG, job.id, user=office, kind="WORKMANSHIP", description="All finish carpentry", term_months=24,
                       starts_on=date(2026, 12, 1), submission_token="seed-warranty")
        # one warranty that ends within 60 days, so the expiry reminder has something to send
        W.add_warranty(ORG, job.id, user=office, kind="EQUIPMENT", description="Boiler", provider="Synthetic Boilers",
                       term_months=12, starts_on=date.today().replace(year=date.today().year - 1) + timedelta(days=30),
                       submission_token="seed-warranty-expiring")
        db.session.commit()
        week = _week(ORG, office)
        return {"app": app, "quote": quote.number, "link": sent["link"], "call_id": call.id, "call": call.number, "job_id": job.id,
                **week}


# Expected money for the working week (all synthetic; every figure is also asserted by tests/test_v2_field_week_from_seed.py):
#   Electrical  QQ-0001   2 outlets x 75 + service call 300 = 450.00, HST 13% = 58.50, invoice 508.50
#   Plumbing    walk-in   flat 400.00, HST 13% = 52.00, invoice 452.00 (a first payment of 452 keyed wrong is reversed, 425 entered)
#   GC          kitchen   accepted proposal; 30% deposit invoice = 3,988.23 (a second identical entry is stopped as a twin)
#   Steel       mezzanine a construction job on its own customer; it must show no invoice and no service money
WEEK_TRADES = ("general_contractor", "electrical", "plumbing", "steel")


def _week(ORG, office):
    """The rest of the four-trade week, in the SAME company (reset guards need exactly one company, the two seeded sign-ins and only
    synthetic addresses). Plumbing: a walk-in call nobody is assigned to yet. GC: an accepted proposal ready for a deposit invoice.
    Steel: a job on its own customer. Electrical is the seeded quick quote. Nothing is sent."""
    from datetime import date as _date

    from app import db
    from app.models import Client, Project
    from app.models.company_admin import ClientContact, ClientLocation
    from app.services import create_estimate, service_work_orders as sw, trade_profiles
    from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing
    from app.services.proposals import create_proposal, create_proposal_template, update_proposal_status
    from tests.proposal_issue_support import make_issuable

    trade_profiles.seed_starter_profiles()
    for key in WEEK_TRADES:
        trade_profiles.enable_trade(ORG, key, user_id=office.id)

    def party(name, email, site):
        c = Client(organization_id=ORG, name=name, email=email)
        db.session.add(c)
        db.session.flush()
        loc = ClientLocation(organization_id=ORG, client_id=c.id, label=site, is_service=True)
        con = ClientContact(organization_id=ORG, client_id=c.id, name=f"{name} contact", email=email)
        db.session.add_all([loc, con])
        db.session.flush()
        return c, loc, con

    bakery, bloc, bcon = party("Synthetic Bakery", "bakery@synthetic.test", "Bakery shop")
    walk_in = sw.create(ORG, user=office, client_id=bakery.id, location_id=bloc.id, contact_id=bcon.id, summary="Burst pipe",
                        submission_token="seed-walk-in")
    marsh, _l, _c = party("Synthetic Marsh Family", "marsh@synthetic.test", "Marsh house")
    gc = Project(organization_id=ORG, client_id=marsh.id, name="Synthetic kitchen renovation", status="Active",
                 address="1 Synthetic Lane, Ottawa ON")
    db.session.add(gc)
    db.session.commit()
    estimate = create_estimate(project_id=gc.id, estimate_number="EST-SYN-0001", title="Kitchen", organization_id=ORG)
    version = estimate.current_version
    add_manual_line(create_section(version, name="Kitchen"), line_type="Custom", description="Cabinets and install", quantity=1,
                    unit="ls", unit_cost=10000, markup_percent=0)
    update_version_pricing(version, overhead_percent=10, profit_percent=10, tax_percent=13)
    make_issuable(version)
    template = create_proposal_template(organization_id=ORG, name="Synthetic template", company_name="Synthetic Contracting",
                                        is_default=True, is_active=True)
    proposal = create_proposal(estimate=estimate, version=version, template=template, title="Kitchen proposal", status="Draft",
                               valid_until=_date(2099, 12, 31), organization_id=ORG)
    update_proposal_status(proposal, "Accepted")
    steel_client, _l2, _c2 = party("Synthetic Ridge Steel", "steel@synthetic.test", "Steel yard")
    steel = Project(organization_id=ORG, client_id=steel_client.id, name="Synthetic mezzanine frame", status="Active",
                    address="9 Synthetic Road, Ottawa ON")
    db.session.add(steel)
    db.session.commit()
    return {"walk_in_id": walk_in.id, "walk_in": walk_in.number, "gc_project_id": gc.id, "gc_proposal_id": proposal.id,
            "steel_project_id": steel.id, "bakery_id": bakery.id}


MARKER_MAGIC = "CALIBRAYTAI-V2-SYNTHETIC-FIELD-TEST"
APPLICATION_ID = 0x56324654  # "V2FT": set on the file at build, never on a real database
SYNTHETIC_EMAIL_SUFFIXES = ("@synthetic.test", "@example.invalid", "@example.test")


class NotResettable(SystemExit):
    """Raised with a plain reason. Reset removes nothing unless EVERY check passes."""


def _stamp(path: str, counts_note: str = ""):
    """Mark the freshly built file as a synthetic field-test file: a pragma id AND a marker row, written by this script only."""
    import sqlite3

    con = sqlite3.connect(path)
    try:
        con.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        con.execute("CREATE TABLE IF NOT EXISTS _synthetic_seed (magic TEXT NOT NULL, made_by TEXT NOT NULL, made_utc TEXT NOT NULL)")
        con.execute("INSERT INTO _synthetic_seed VALUES (?, ?, ?)",
                    (MARKER_MAGIC, "scripts/v2_field_test_seed.py", datetime.utcnow().isoformat()))
        con.commit()
    finally:
        con.close()


def check_resettable(path: str) -> str:
    """Return the absolute path if (and only if) it is an UNTOUCHED-BY-REAL-USE synthetic seed file. Never relies on an email
    address alone: the file needs the application id AND the marker row this script wrote, exactly one company, exactly the
    two seeded sign-ins, only synthetic customer addresses, nothing actually sent, and nobody holding the file open."""
    import sqlite3
    import stat as _stat

    raw = path
    if os.path.islink(raw):
        raise NotResettable(f"{raw} is a symbolic link; nothing was removed.")
    path = os.path.abspath(raw)
    if not path.endswith(".db"):
        raise NotResettable(f"{path} is not a .db file; nothing was removed.")
    if not os.path.isfile(path) or not _stat.S_ISREG(os.stat(path).st_mode):
        raise NotResettable(f"{path} is not an existing regular file; nothing was removed.")
    protected = [str(ROOT / "instance"), str(ROOT / "migrations"), str(ROOT / "app")]
    if any(path == p or path.startswith(p + os.sep) for p in protected):
        raise NotResettable(f"{path} is inside the application folders; nothing was removed.")
    if os.path.exists(path + "-wal") and os.path.getsize(path + "-wal") > 0:
        raise NotResettable(f"{path} has unsaved write-ahead data, so something is using it; nothing was removed.")
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=0.2)
    except sqlite3.Error:
        raise NotResettable(f"{path} could not be opened as a database; nothing was removed.")
    try:
        try:
            app_id = con.execute("PRAGMA application_id").fetchone()[0]
            marker = con.execute("SELECT magic, made_by FROM _synthetic_seed").fetchall()
            orgs = con.execute("SELECT COUNT(*) FROM organizations").fetchone()[0]
            users = sorted(r[0] for r in con.execute("SELECT email FROM users"))
            client_emails = [r[0] for r in con.execute("SELECT email FROM clients WHERE email IS NOT NULL AND email <> ''")]
            contact_emails = [r[0] for r in con.execute("SELECT email FROM client_contacts WHERE email IS NOT NULL AND email <> ''")]
            odd_mail = con.execute("SELECT COUNT(*) FROM transactional_messages WHERE status <> 'LOCAL_CAPTURED'").fetchone()[0]
        except sqlite3.Error as exc:
            raise NotResettable(f"{path} does not look like a seeded database ({exc.__class__.__name__}); nothing was removed.")
    finally:
        con.close()
    if app_id != APPLICATION_ID or marker != [(MARKER_MAGIC, "scripts/v2_field_test_seed.py")]:
        raise NotResettable(f"{path} was not made by this seed script (no marker); nothing was removed.")
    if orgs != 1:
        raise NotResettable(f"{path} holds {orgs} companies; a seed file has exactly one. Nothing was removed.")
    if users != sorted((OFFICE[0], TECH[0])):
        raise NotResettable(f"{path} has sign-ins other than the two seeded ones; nothing was removed.")
    real = [e for e in client_emails + contact_emails if not e.lower().endswith(SYNTHETIC_EMAIL_SUFFIXES)]
    if real:
        raise NotResettable(f"{path} holds a customer address that is not synthetic; nothing was removed.")
    if odd_mail:
        raise NotResettable(f"{path} records an email that was not just captured; nothing was removed.")
    probe = sqlite3.connect(path, timeout=0.2)
    try:
        probe.execute("BEGIN EXCLUSIVE")  # fails if any other connection (a running server) has the file open
        probe.execute("ROLLBACK")
    except sqlite3.Error:
        raise NotResettable(f"{path} is in use right now (stop the server first); nothing was removed.")
    finally:
        probe.close()
    return path


def _reset(path: str):
    """Delete a previously SEEDED synthetic file so it can be built again, after check_resettable passes."""
    path = check_resettable(path)
    for suffix in ("", "-wal", "-shm", "-journal"):
        if os.path.exists(path + suffix):
            os.remove(path + suffix)
    print(f"Removed the earlier synthetic file {path}.")


def main(argv):
    serve = "--serve" in argv
    reset = "--reset" in argv
    args = [a for a in argv[1:] if a not in ("--serve", "--reset")]
    if reset and len(args) == 1:
        _reset(args[0])
    if len(args) != 1 or args[0].startswith(("sqlite:", "postgres", "mysql", "http")):
        raise SystemExit("usage: python scripts/v2_field_test_seed.py [--reset] [--serve] /path/to/new-file.db")
    out = build(os.path.abspath(args[0]))
    base = "http://localhost:5000"
    print(f"""SYNTHETIC DATABASE {args[0]}
Office sign-in : {OFFICE[0]} / {OFFICE[1]}
Technician     : {TECH[0]} / {TECH[1]}   (Field-only login, as a real crew login is: use a phone-sized window; first sign-in opens Training. Select Start my Field Crew training, then Open Field for /field/today)
Entry points (every address below except 'Technician today' is for the OFFICE sign-in; the technician is sent to /field/today from any of them)
  Service calls            {base}/service            (call {out['call']} is in progress for the technician)
  Technician today         {base}/field/today        (add time, part, photo, then 'Work done')
  Quick quotes             {base}/service/quotes     ({out['quote']} is sent; email was CAPTURED, not sent)
  Customer review page     {out['link']}
  Warranty and handover    {base}/projects/{out['job_id']}/warranty   (job is closed; 'Email the handover' is captured)
  Warranties ending soon   {base}/projects/warranties/expiring       (Boiler ends soon; reminders are captured)
  The four-trade week (docs/testing/v2-field-test-walkthrough.md has the expected money)
    Electrical   {base}/service/quotes            ({out['quote']}: 450.00 + 13% HST = 508.50 once invoiced)
    Plumbing     {base}/service/{out['walk_in_id']}               (walk-in {out['walk_in']}, no one assigned: dispatch it, flat 400.00 + HST = 452.00)
    GC           {base}/accounting/projects/{out['gc_project_id']}/invoices/new   (accepted proposal; 30% deposit = 3,988.23)
    Steel        {base}/projects/{out['steel_project_id']}               (its own customer; no invoice, no service money)
Start again: python scripts/v2_field_test_seed.py --reset {args[0]}   (removes only an untouched synthetic seed file; see docs/testing/v2-field-test-walkthrough.md)
Nothing was sent anywhere; no live service was contacted.""")
    if serve:
        out["app"].run(port=5000)


if __name__ == "__main__":
    main(sys.argv)
