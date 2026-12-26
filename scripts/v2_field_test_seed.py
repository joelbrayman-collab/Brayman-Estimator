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
    from app import create_app, db

    if os.path.exists(path):
        raise SystemExit(f"{path} already exists. Pick a new file name; this never touches an existing database.")
    app = create_app({"TESTING": True, "CALIBRAYTAI_HOSTED": "0", "SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}",
                      "SECRET_KEY": "synthetic-field-test", "TRAINING_ENVIRONMENT": True})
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
        create_membership(tech, ORG, is_active=True)
        db.session.commit()
        person = _person(office, name="Synthetic Tech")
        _profile(person, office, 26, effective_from=date(2026, 1, 1))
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
        return {"app": app, "quote": quote.number, "link": sent["link"], "call_id": call.id, "call": call.number, "job_id": job.id}


def _reset(path: str):
    """Delete a previously SEEDED synthetic file so it can be built again. Refuses anything that is not a local .db file that
    holds the synthetic office sign-in, so it can never remove a real database."""
    import sqlite3

    path = os.path.abspath(path)
    if not path.endswith(".db") or not os.path.isfile(path):
        raise SystemExit(f"{path} is not an existing .db file; nothing was removed.")
    try:
        found = sqlite3.connect(f"file:{path}?mode=ro", uri=True).execute(
            "SELECT 1 FROM users WHERE email = ?", (OFFICE[0],)).fetchone()
    except sqlite3.Error:
        found = None
    if not found:
        raise SystemExit(f"{path} was not made by this seed script; nothing was removed.")
    os.remove(path)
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
Technician     : {TECH[0]} / {TECH[1]}   (use a phone-sized window on /field/today)
Entry points
  Service calls            {base}/service            (call {out['call']} is in progress for the technician)
  Technician today         {base}/field/today        (add time, part, photo, then 'Work done')
  Quick quotes             {base}/service/quotes     ({out['quote']} is sent; email was CAPTURED, not sent)
  Customer review page     {out['link']}
  Warranty and handover    {base}/projects/{out['job_id']}/warranty   (job is closed; 'Email the handover' is captured)
  Warranties ending soon   {base}/projects/warranties/expiring       (Boiler ends soon; reminders are captured)
Start again from scratch: python scripts/v2_field_test_seed.py --reset {args[0]}
Nothing was sent anywhere; no live service was contacted.""")
    if serve:
        out["app"].run(port=5000)


if __name__ == "__main__":
    main(sys.argv)
