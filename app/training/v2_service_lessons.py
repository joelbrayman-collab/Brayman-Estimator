"""Contractor module 18 and Field Crew module 10: quick quotes and service calls from the first phone call to the paid invoice,
and warranty and handover at closeout (V2-027, 056, 058, 059, 082, 094, 095). Kept apart from the other lesson files so they
merge cleanly; attached once in content._load. Every page named exists; nothing here shows a price to the crew.

Practice data comes from `python scripts/v2_field_test_seed.py <new .db>` (synthetic; email is captured, never sent)."""
from __future__ import annotations

from app.models.training import PATHWAY_CONTRACTOR, PATHWAY_FIELD_CREW, ROLE_FIELD, ROLE_OFFICE, ROLE_OWNER
from app.training.content import APP_FIELD, APP_OFFICE, Lesson, Module, Step, UatCase

ROLES = (ROLE_OWNER, ROLE_OFFICE)
HELP = "Still stuck? Write a note under My notes and feedback."

C18 = Module(
    key="c18", pathway=PATHWAY_CONTRACTOR, number=18, title="Service calls, quick quotes and warranty",
    summary="Quote a small job in a minute, send it for the customer to read on their phone, turn the accepted quote into a "
            "call for a technician, approve the technician's time and parts, invoice, record the payment, and at the end of a "
            "big job hand over the warranty. Email stays captured on the training site.",
    roles=ROLES,
    lessons=(
        Lesson(
            key="c18-quick-quote", title="Quote a small job and send it",
            what="Write a quick quote, send it, and see it accepted by the customer or by you for them.",
            why="A $450 outlet job should not need a full estimate. The customer reads the same frozen quote and PDF you sent, "
                "and what they accepted cannot be changed afterwards.",
            steps=(
                Step(title="Start a quote", app=APP_OFFICE, where="Service → Quick quotes → New quote", endpoint="service_work_orders.quotes",
                     do="Pick the customer, the site and the contact. Add one or two lines. Save",
                     expect="The quote is saved as a draft with its number (QQ-0001) and the tax worked out.",
                     if_wrong="No site to pick? Add a service site on the customer first (Clients → the customer)."),
                Step(title="Send it", app=APP_OFFICE, where="The quote", do="Press Email to customer",
                     expect="A line says Captured, not sent on the training site. The quote is now frozen: editing it makes a new draft.",
                     if_wrong="No email address? Add one to the contact, or download the PDF and send it yourself."),
                Step(title="See the customer's view", app=APP_OFFICE, where="The quote → customer page link",
                     do="Open the link on your phone", expect="A short page with the quote, a PDF button, and big Accept and Decline buttons.",
                     if_wrong="Page says the link is no longer in use? A newer link replaced it. Send a new one."),
                Step(title="Accept it for a customer on the phone", app=APP_OFFICE, where="The quote", do="Press Record acceptance and type their name",
                     expect="The quote shows Accepted by (name) with the method. This is a typed acceptance, not a CaliSIGN signature.",
                     if_wrong="Quote already declined? Make a new quote."),
            ),
            exercise="On the training site make a $450 quote, send it, open the customer page on a phone-sized window, accept it "
                     "there, then try to edit the quote and read what the page says.",
        ),
        Lesson(
            key="c18-service-call", title="Run a service call to a paid invoice",
            what="Turn an accepted quote into a call, assign a technician, approve their entries, invoice and take payment.",
            why="Every hour and part the technician enters waits for you. Nothing is billed until you approve it, and the invoice "
                "is made from what you approved.",
            steps=(
                Step(title="Make the call", app=APP_OFFICE, where="The accepted quote", do="Press Make a service call",
                     expect="A call (SC-0001) with the same customer, site and price. Pressing it twice never makes a second call.",
                     if_wrong="Not accepted yet? Accept or record the acceptance first."),
                Step(title="Assign the technician", app=APP_OFFICE, where="Service → the call", endpoint="service_work_orders.index",
                     do="Choose the technician and a start time. Assign",
                     expect="The call shows on that person's Field Today (Field module 10).",
                     if_wrong="The person is not in the list? Only active people with Field access can be assigned."),
                Step(title="Approve time and parts", app=APP_OFFICE, where="The call → Time, parts and photos",
                     do="Approve each line. For a part, type what you charge",
                     expect="Approved lines turn green. A rejected line goes back to the technician with your reason.",
                     if_wrong="Already invoiced? Void the invoice first, then change the line."),
                Step(title="Customer confirms, then invoice", app=APP_OFFICE, where="The call",
                     do="Record the customer's confirmation, then press Create invoice",
                     expect="Invoice SINV-0001 with the PDF. Email invoice says Captured, not sent.",
                     if_wrong="Create invoice is greyed out? A confirmation or an approved line is missing; the page says which."),
                Step(title="Record payment and close out", app=APP_OFFICE, where="The call → Payments",
                     do="Type the amount received and Save, then press Close out",
                     expect="Balance reaches $0.00; Close out works only when nothing is waiting on you.",
                     if_wrong="Amount is more than the balance? The page refuses it; type what was really paid."),
            ),
            exercise="Run the seeded call SC-0001 to paid: approve the technician's hours and part, invoice, record a payment that "
                     "pays it in two parts, and close it out.",
        ),
        Lesson(
            key="c18-warranty-handover", title="Warranty and handover at closeout",
            what="Close a big job, record each warranty, email the handover and remind customers before a warranty ends.",
            why="Customers call about warranty work months later. A register that knows the end dates, and a handover the customer "
                "already has, stops arguments and lost callbacks.",
            steps=(
                Step(title="Close the job", app=APP_OFFICE, where="The project → Close out",
                     do="Finish the punch list, then close the project",
                     expect="The project shows Closed. Open punch items must be confirmed in words before it will close.",
                     if_wrong="Press Back and finish or confirm the open items."),
                Step(title="Record the warranties", app=APP_OFFICE, where="The project → Warranties, callbacks and the handover summary",
                     do="Add each warranty: kind, what it covers, months, start date", 
                     expect="Each shows its end date and In force, Expires soon (within 60 days) or Expired.",
                     if_wrong="Wrong end date? Check the start date; the end is the start plus the months."),
                Step(title="Email the handover", app=APP_OFFICE, where="The project → Warranty → Email the handover",
                     do="Leave the box blank to use the customer's email, then press Email the handover",
                     expect="The PDF is attached and the list says Captured, not sent. It works only on a closed job.",
                     if_wrong="No customer email? Type one in the box or download the PDF."),
                Step(title="Remind before expiry", app=APP_OFFICE, where="Warranty → All warranties ending soon",
                     endpoint="warranty.expiring", do="Press Remind the customers",
                     expect="One captured reminder per warranty, never twice. Customers with no email are counted so you can phone them.",
                     if_wrong="Nothing listed? No warranty ends in the next 60 days."),
                Step(title="Log a callback", app=APP_OFFICE, where="The project → Warranty → Log a callback",
                     do="Describe the problem, choose the warranty, tick Open a service call", 
                     expect="A service call opens for the same customer and site. An expired warranty asks you to confirm you are honouring it.",
                     if_wrong="The job has no site on file? Add one to the project first."),
            ),
            exercise="On the seeded closed job: add a warranty, email the handover, remind customers about the Boiler, log a "
                     "callback under it and see the service call it opens.",
        ),
    ),
)

F10 = Module(
    key="f10", pathway=PATHWAY_FIELD_CREW, number=10, title="Service calls on your phone",
    summary="Start the call the office sent you, add your hours, parts and photos as you go, and tell the office the work is done "
            "so the customer can confirm. Field never shows money.",
    roles=(ROLE_FIELD,),
    lessons=(
        Lesson(
            key="f10-service-call", title="Do a service call",
            what="Start your call, record what you did, and send it back for the customer to confirm.",
            why="Your hours and parts are what the office works from. Add them while you are on site and the office can approve "
                "them the same day.",
            steps=(
                Step(title="Find your call", app=APP_FIELD, where="Field → Today → Service calls today",
                     do="Look for the call with the customer's name and address",
                     expect="The call shows the time, customer, site and contact, with Call and Directions buttons. A call you started "
                            "yesterday and did not finish is still there.",
                     if_wrong="No call? The office has not assigned it to you. Call the office."),
                Step(title="Start", app=APP_FIELD, where="Today → your call", do="Press Start this job",
                     expect="Add time, Add part and Add photo appear.", if_wrong="Start missing? It is already started."),
                Step(title="Add time, a part, a photo", app=APP_FIELD, where="Today → your call",
                     do="Type the hours and what you did, press Add time. Type how many and the part, press Add part. Take a photo, press Add photo",
                     enter="1.5 hours, Replaced thermostat",
                     expect="Each appears under your call as Waiting for the office, then Approved or Sent back with the office's reason.",
                     if_wrong="Nothing appeared? Pressing twice does not double it; check your signal and press once more."),
                Step(title="Work done", app=APP_FIELD, where="Today → your call", do="Press Work done: ask customer to confirm",
                     expect="The call moves to Waiting for the customer. It is not lost.", if_wrong="Button missing? Start the call first."),
            ),
            exercise="With the seeded call SC-0001 on a phone-sized window: add 1.5 hours and a part, find them on the list, then press Work done.",
        ),
    ),
)

MODULES = (C18, F10)

UAT_CASES = (
    UatCase(key="uat-c18-quote-to-paid", pathway=PATHWAY_CONTRACTOR, module_key="c18", title="Quick quote to paid invoice",
            start="Service → Quick quotes", action="Quote, send, accept on the customer page, make the call, approve the technician's "
            "entries, invoice, pay in two parts, close out.",
            expected="One call only; the accepted quote cannot be edited; the invoice equals what was approved; the balance reaches $0.00; "
                     "both emails say Captured, not sent.", roles=ROLES),
    UatCase(key="uat-c18-warranty-handover", pathway=PATHWAY_CONTRACTOR, module_key="c18", title="Warranty, handover and reminder",
            start="Project → Warranties", action="Close a job, add two warranties, email the handover, press Remind twice, log a callback.",
            expected="Handover only on a closed job; one reminder per warranty; the callback opens a service call; nothing is sent.", roles=ROLES),
    UatCase(key="uat-f10-service-call", pathway=PATHWAY_FIELD_CREW, module_key="f10", title="A service call on the phone",
            start="Field → Today", action="Start the call, add hours, a part and a photo, press Work done.",
            expected="Your entries show with their status, no money amount appears anywhere, and the finished call shows under Waiting for the customer.",
            roles=(ROLE_FIELD,)),
)


def attach(modules, uat_cases):
    out = list(modules)
    for module in MODULES:
        if all(m.key != module.key for m in out):
            last = max((i for i, m in enumerate(out) if m.pathway == module.pathway), default=len(out) - 1)
            out.insert(last + 1, module)
    cases = list(uat_cases)
    have = {c.key for c in cases}
    for case in UAT_CASES:
        if case.key not in have:
            cases.append(case)
    return tuple(out), tuple(cases)
