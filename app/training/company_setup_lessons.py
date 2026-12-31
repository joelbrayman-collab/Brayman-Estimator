"""Contractor module 17: set up a company, invite the team and keep customer contacts and sites (V2-001, 002, 005, 006,
015, 016, 017). Kept apart from the other lesson files so they merge cleanly; attached once in content._load."""
from __future__ import annotations

from app.models.training import PATHWAY_CONTRACTOR, ROLE_OFFICE, ROLE_OWNER
from app.training.content import APP_OFFICE, Lesson, Module, Step, UatCase

ROLES = (ROLE_OWNER, ROLE_OFFICE)
HELP = "Still stuck? Write a note under My notes and feedback."

C17 = Module(
    key="c17", pathway=PATHWAY_CONTRACTOR, number=17, title="Your company, your team, your customers",
    summary="The company administrator saves the company name, logo and colours, invites an office person and a crew "
            "member (the crew member sees Field only, never wages), removes access when someone leaves, and keeps every "
            "contact and every job site for each customer.",
    roles=ROLES,
    lessons=(
        Lesson(
            key="c17-brand-and-team", title="Brand the company and invite your team",
            what="Save how customers see the company, then add one office person and one crew member.",
            why="Customers see your name and logo on every proposal. The crew sees only the work: no wages, prices or "
                "office pages. Removing someone ends their access straight away.",
            steps=(
                Step(title="Open the brand profile", app=APP_OFFICE, where="Settings → Brand Profile",
                     do="Open Brand Profile", endpoint="settings.brand_profile",
                     expect="A form with company name, tagline, address, phone, email, website, two colours and a logo.",
                     if_wrong="Page not found? Only the company administrator can open it. " + HELP),
                Step(title="Save the brand", app=APP_OFFICE, where="Brand Profile",
                     do="Fill in the name and colours. Press Save", enter="Your own company name and colours",
                     expect="Brand Profile saved. The setup checklist now ticks 'Your name, logo and colours'.",
                     if_wrong="A red message names the box to fix. Fix it and press Save again."),
                Step(title="Add an office person", app=APP_OFFICE, where="Settings → People & Access → Add a person",
                     do="Type the name and email. Leave Field only unticked. Add", endpoint="people_access.new",
                     expect="The person is listed. You are shown a one-time link to give them so they choose their own password.",
                     if_wrong="Email already used? That person already signs in to another company: use a different address."),
                Step(title="Add a crew member", app=APP_OFFICE, where="Settings → People & Access → Add a person",
                     do="Type the name and email. Tick Field only. Add",
                     expect="The person is listed as Field only: Field pages and their own account, no office pages, no wages.",
                     if_wrong="Not marked Field only? Open the person and press Mark Field only."),
                Step(title="Remove access", app=APP_OFFICE, where="People & Access → the person → Deactivate",
                     do="Leave new sign-ins active. Only press Deactivate to remove access", expect="They are signed out at once and cannot sign in. Reactivate brings them back.",
                     if_wrong="You cannot deactivate yourself or the company owner. Ask the owner."),
            ),
            exercise="Brand your practice company, add one office person and one Field-only crew member, check the crew "
                     "member cannot open People & Access, then deactivate and reactivate them.",
        ),
        Lesson(
            key="c17-contacts-and-sites", title="Customer contacts and sites",
            what="Keep several contacts and several job sites for one customer.",
            why="Property managers and builders have a site contact, a billing contact and a project manager, and many "
                "buildings. Pick the right ones when you quote, bill or log a service call.",
            steps=(
                Step(title="Open the customer", app=APP_OFFICE, where="Customers → the customer → Contacts and sites for this customer",
                     do="Press Contacts and sites", endpoint="clients.list_clients",
                     expect="Two lists, Contacts and Sites, each with an Add form.",
                     if_wrong="Customer not listed? Add it first with New Client."),
                Step(title="Add contacts", app=APP_OFFICE, where="Contacts and sites → Add contact",
                     do="Add a site contact, a billing contact and a project manager. Tick main contact on one",
                     expect="All three are listed; one says (main contact). Make main changes it; Remove takes one off the list.",
                     if_wrong="Name box empty? Every contact needs a name."),
                Step(title="Add sites", app=APP_OFFICE, where="Contacts and sites → Add site",
                     do="Add a warehouse as Service and a mailing address as Billing only. Enter access notes for the warehouse",
                     expect="Both addresses appear here. Only the warehouse offers Start a project here and appears on New service call.",
                     if_wrong="If work is also done at the mailing address, select Billing and service and press Change. To correct an address, select Edit beside the site, "
                              "check the unit and postal code, then choose Save site. Ask the crew to refresh Today to see "
                              "the correction. A quote already sent keeps its original address. "
                              "If you cancel as the supplier confirms, reports a problem or marks delivery, only the first change saves. "
                              "If you save first, the order stays Cancelled. "
                              "If the supplier saves first, their update stands. "
                              "Refresh and check for Cancelled before placing a replacement."),
            ),
            exercise="Give one practice customer three contacts and two sites, change the main contact, remove the billing address, "
                     "then start a service call and check only the remaining site is offered.",
        ),
        Lesson(
            key="c17-recipients-and-job-site", title="Send to the right contact, and link the job site",
            what="Choose which of the customer's contacts receives a proposal, change order, contract or invoice, and link "
                 "the job to one of the customer's saved sites.",
            why="The person who signs is often not the person who pays. Sending to the right contact means the right "
                "person gets the link, and the job's saved site keeps the access notes with the job.",
            steps=(
                Step(title="Choose who a proposal goes to", app=APP_OFFICE, where="Proposal → Send to",
                     do="Open the Send to list and pick a contact. Leave it on The client on file to send to the customer's own email",
                     expect="Only contacts with an email address are listed. The sent proposal and its invitation go to the contact you picked.",
                     if_wrong="Contact missing? Open the customer's Contacts and sites and add an email to that contact."),
                Step(title="Choose who a change order or contract goes to", app=APP_OFFICE,
                     where="Change order or Contract → Send for signature → Send to",
                     do="Pick the contact, then send", expect="The signing link goes to that contact only.",
                     if_wrong="Check the contact email. If a link went to the wrong person, open Void this signing request, enter a reason and press Void signing request. Resending or copying can leave the earlier link active."),
                Step(title="Choose who an invoice is billed to", app=APP_OFFICE, where="Invoice → Bill to",
                     do="While the invoice is a draft, pick a contact in Bill to and save",
                     expect="Bill to shows that contact's name and email. Once the invoice is sent it is locked.",
                     if_wrong="Cannot change it? Sent invoices keep the contact they were sent to. Void and replace the draft instead."),
                Step(title="Link the job to a saved site", app=APP_OFFICE, where="Project → Saved site → Choose or Change",
                     do="Pick one of the customer's saved sites and press Save site",
                     expect="The project page shows the site. The address printed on documents does not change.",
                     if_wrong="Check the customer and the address use in Contacts and sites. Keep current link preserves a former site. To clear it, select No saved site and press Save site."),
            ),
            exercise="Send a practice proposal to your billing contact, send a draft invoice to the project manager, then "
                     "link the job to the customer's warehouse site and check the address on the proposal did not change.",
        ),
    ),
)

UAT_CASES = (
    UatCase(key="uat-c17-company-team", pathway=PATHWAY_CONTRACTOR, module_key="c17",
            title="Brand the company, invite office and crew, remove access", start="Settings → Brand Profile",
            action="Save the brand, add an office person and a Field-only person, sign in as the Field-only person, "
                   "then deactivate them.",
            expected="Brand saved; the Field-only person reaches Field but not People & Access or any wage page; after "
                     "Deactivate they cannot sign in.", roles=ROLES),
    UatCase(key="uat-c17-contacts-sites", pathway=PATHWAY_CONTRACTOR, module_key="c17",
            title="Several contacts and sites for one customer", start="Clients → a customer → Contacts and sites",
            action="Add three contacts and two sites, change the main contact, remove the billing address, start a service call.",
            expected="One main contact at all times; the removed site is not offered on the service call.", roles=ROLES),
    UatCase(key="uat-c17-recipients-site", pathway=PATHWAY_CONTRACTOR, module_key="c17",
            title="Send to a chosen contact and link the job site", start="Proposal → Send to",
            action="Send a proposal to a chosen contact, bill a draft invoice to another contact, link the job to a saved site.",
            expected="Each document goes to the contact chosen; the invoice's Bill to is locked once sent; the project shows "
                     "the saved site and its printed address is unchanged.", roles=ROLES),
)


def attach(modules, uat_cases):
    out = list(modules)
    if all(m.key != C17.key for m in out):
        last = max((i for i, m in enumerate(out) if m.pathway == C17.pathway), default=len(out) - 1)
        out.insert(last + 1, C17)
    cases = list(uat_cases)
    have = {c.key for c in cases}
    for case in UAT_CASES:
        if case.key not in have:
            cases.append(case)
    return tuple(out), tuple(cases)
