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
                Step(title="Start a quote", app=APP_OFFICE, where="Service calls → Quick quotes → New quote", endpoint="service_work_orders.quotes",
                     do="Pick the customer, the site and the contact. Add one or two lines. Save",
                     expect="The quote is saved as a draft with its number (QQ-0001) and the tax worked out.",
                     if_wrong="No site to pick? Add a service site first: Customers → Contacts and sites for the customer → add a site marked Service."),
                Step(title="Send it", app=APP_OFFICE, where="The quote", do="Press the Send the quote button (it names the address it will email; with no email it offers Make the link only)",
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
                Step(title="Make the call", app=APP_OFFICE, where="The accepted quote", do="Choose a technician under Send someone now and set When, or leave Not yet to assign later. Press Make the call",
                     expect="A call with the same customer, site and price. Pressing it twice never makes a second call.",
                     if_wrong="Not accepted yet? Accept or record the acceptance first."),
                Step(title="Assign the technician", app=APP_OFFICE, where="Service calls → the call", endpoint="service_work_orders.index",
                     do="If unassigned, choose Who and When under Send someone and press Save assignment. Otherwise check the scheduled technician and time",
                     expect="The call shows on that person's Field Today (Field module 10).",
                     if_wrong="The person is not in the list? Only active people with Field access can be assigned."),
                Step(title="Approve time and parts", app=APP_OFFICE, where="The call → Time, parts and photos",
                     do="Approve each time and part line. For a part, type what you charge. Photos show Approved already and need nothing",
                     expect="Approved lines turn green. A rejected line needs your reason and bills nothing. To get a corrected entry, "
                            "type what to put right under Send back to the technician and press Send back to technician.",
                     if_wrong="Already invoiced? Void the invoice first, then change the line."),
                Step(title="Customer confirms, then invoice", app=APP_OFFICE, where="The call",
                     do="Record the customer's confirmation, then press Create invoice",
                     expect="Invoice SINV-0001 with the PDF. Email invoice says Captured, not sent.",
                     if_wrong="Create invoice is greyed out? A confirmation or an approved line is missing; the page says which."),
                Step(title="Record payment and close out", app=APP_OFFICE, where="The call → Payments",
                     do="Type the amount received and Save, then press Close out. If the customer pays in two equal parts on the same day, "
                        "tick This is a second, separate payment of the same amount for the second part",
                     expect="Balance reaches $0.00; Close out works only when nothing is waiting on you.",
                     if_wrong="Amount is more than the balance? The page refuses it; type what was really paid. Entered the same payment twice by mistake? "
                              "Type the reason in the Why box beside the duplicate first, then press Reverse (the button does nothing until Why is filled in); the balance goes back up and the history keeps both."),
            ),
            exercise="Do this after the technician has pressed Work done on SC-0001 (Field module 10, first lesson). Run the seeded call "
                     "SC-0001 to paid: approve the technician's hours and part, invoice, record a payment that pays it in two parts, "
                     "and close it out. SC-0001 is finished here, so the deficiencies lessons use SC-0002.",
        ),
        Lesson(
            key="c18-deficiencies", title="Put right what is left before you close a call",
            what="See what the technician or you noted as still to put right, mark each one fixed, or leave it with a reason.",
            why="A call with an open deficiency will not close out. That keeps a loose cover plate or an unpainted patch from being "
                "billed as finished work.",
            steps=(
                Step(title="Send the second call to the technician", app=APP_OFFICE, where="Service calls → SC-0002 (Burst pipe) → Send someone",
                     endpoint="service_work_orders.index",
                     do="Assign the call to Synthetic Tech under Who, set When to a time today and press Save assignment",
                     expect="SC-0002 shows as scheduled for the technician and appears on their Field Today. SC-0001 is not used here; it is already finished.",
                     if_wrong="Asked to confirm a double booking? Choose another time; the technician is booked near then."),
                Step(title="Note one", app=APP_OFFICE, where="Service calls → the call → Deficiencies", endpoint="service_work_orders.index",
                     do="Type what still needs putting right and press Note it",
                     expect="It shows in the list as open with your name. Pressing it twice never adds a second one.",
                     if_wrong="No box? The call is already closed; deficiencies cannot be added to a closed call."),
                Step(title="Mark it fixed", app=APP_OFFICE, where="The call → Deficiencies → the item",
                     do="Press Mark fixed once the work is done", expect="The item shows fixed, with who fixed it.",
                     if_wrong="Item missing? It belongs to another call or another company; only this call's items are listed."),
                Step(title="Or leave it as it is", app=APP_OFFICE, where="The call → Deficiencies → the item",
                     do="Type why, then press Leave as it is", enter="Customer will paint it themselves",
                     expect="The item shows left as it is with your reason. A reason is required, and only the office can do this.",
                     if_wrong="Refused? The reason box is empty."),
                Step(title="Close out", app=APP_OFFICE, where="The call → Close out this call",
                     do="Press Close out once nothing is open",
                     expect="While an item is open the page says how many are still open and does not close.",
                     if_wrong="Still blocked? Read the list under Close out; it names what is missing."),
            ),
            exercise="On SC-0002 (send it to Synthetic Tech first): note two deficiencies, fix one, leave the other with a reason, then "
                     "close out the call once it is invoiced and paid. SC-0001 is not used.",
        ),
        Lesson(
            key="c18-holdback-release", title="Release a holdback, or undo the release",
            what="Release the held-back amount on a project invoice when the work is accepted, and undo it if it was pressed by mistake.",
            why="A holdback never releases by itself. Releasing it makes it due now and puts it in the aging; undoing it puts it back. "
                "Both are written to the invoice's history.",
            steps=(
                Step(title="Open the invoice", app=APP_OFFICE, where="Time & Money → Invoices → the invoice", endpoint="accounting.invoices",
                     do="Find the Holdback panel", expect="It says how much is held back and that it is never released by itself.",
                     if_wrong="No Holdback panel? That invoice has no holdback."),
                Step(title="Release it", app=APP_OFFICE, where="The invoice → Holdback",
                     do="Type a note if you want one, then press Release holdback",
                     expect="The panel says Released and the amount is now due. Pressing it twice changes nothing.",
                     if_wrong="Page says the figures changed? Someone paid or edited the invoice; read the new figures and try again."),
                Step(title="Undo a mistaken release", app=APP_OFFICE, where="The invoice → Holdback",
                     do="Type why, then press Undo release", enter="Released on the wrong invoice",
                     expect="The holdback goes back to being held and the due amount drops. Both actions show in the invoice history.",
                     if_wrong="Undo refused? A reason is required."),
            ),
            exercise="On a training invoice with a 10 percent holdback: release it and see the amount due, then undo it with a reason.",
        ),
        Lesson(
            key="c18-day-one-trades", title="Day one for a company with several trades",
            what="Start a plumbing, electrical, HVAC and carpentry company (carpentry is set up as the Framing trade) from its first morning: starter prices, a first quote, "
                 "repeat work and who still owes you.",
            why="Each trade needs prices on the first quote, a way to bring back yearly work, and a list of unpaid service invoices "
                "so nothing is forgotten.",
            steps=(
                Step(title="Add starter prices", app=APP_OFFICE, where="Service calls → Quick quotes → New quote", endpoint="service_work_orders.quotes",
                     do="Press Add starter prices for my trades",
                     expect="A starter price list for each trade your company has switched on appears in the quote menu. Your own prices are never changed.",
                     if_wrong="Nothing added, and the page says the company has no trade or no starter list? The company's trades are chosen by the platform administrator when the company is set up (Platform → Companies); the office cannot switch them on, so ask them. Prices already added are not added twice."),
                Step(title="Quote from the menu", app=APP_OFFICE, where="New quote → the price menu",
                     do="Pick a price from the menu. Leave the description and price blank to fill them in",
                     expect="Description and price fill in. You can change them before saving.",
                     if_wrong="Menu empty? Add the starter prices first."),
                Step(title="Set up repeat work", app=APP_OFFICE, where="Service calls → Maintenance plans", endpoint="service_work_orders.maintenance",
                     do="Save a plan, then press Make calls that are due",
                     expect="One call per plan per due date. Pressing it again makes none.",
                     if_wrong="No calls made? Nothing is due yet."),
                Step(title="Follow up unpaid invoices", app=APP_OFFICE, where="Service calls → Service receivables", endpoint="service_work_orders.receivables",
                     do="Press Send reminder on an overdue invoice",
                     expect="One captured reminder; pressing again says it was already sent. Nothing is sent on the training site.",
                     if_wrong="List empty? No service invoice is overdue."),
            ),
            exercise="On the four-trade training company: add starter prices, quote a plumbing job from the menu, save a yearly plan, and send a reminder.",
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
                     if_wrong="No call? Ask the office to check the assignment and date."),
                Step(title="Start", app=APP_FIELD, where="Today → your call", do="Press Start this job",
                     expect="Add time, Add part and Add photo appear.", if_wrong="If Add time is visible, continue there. Otherwise ask the office to check the call."),
                Step(title="Add time, a part, a photo", app=APP_FIELD, where="Today → your call",
                     do="Type the hours and what you did, press Add time. Type how many and the part, press Add part. Take a photo, press Add photo",
                     enter="1.5 hours, Replaced thermostat",
                     expect="Time and parts appear under your call as Waiting for the office, then Approved or Sent back with the office's reason. "
                            "A photo shows Approved at once: photos need no approval.",
                     if_wrong="Nothing appeared? Pressing twice does not double it; check your signal and press once more."),
                Step(title="Work done", app=APP_FIELD, where="Today → your call", do="Press Work done: ask customer to confirm",
                     expect="The call moves to Waiting for the customer. It is not lost.", if_wrong="Button missing? Start the call first."),
                Step(title="If the office sends it back", app=APP_FIELD, where="Today → your call",
                     do="Read the line that says The office sent this back, add the corrected hours or part, then press Work done again",
                     expect="Your first wrong entry stays on the list as Sent back and bills nothing; only the corrected one is billed. "
                            "Pressing Add or Work done twice by mistake does not double it.",
                     if_wrong="The call is not on Today? It is still waiting for the customer; the office has not sent it back."),
            ),
            exercise="With the seeded call SC-0001 on a phone-sized window (it is already started for you): add 1.5 hours and a part, find "
                     "them on the list, then press Work done. That finishes SC-0001; the next lesson uses SC-0002.",
        ),
        Lesson(
            key="f10-deficiencies", title="Note what is left, then mark it fixed",
            what="Tell the office about anything still to put right on your call, and mark it fixed when you have done it.",
            why="The office cannot close the call while something is open. Noting it keeps the job honest and keeps it from being forgotten.",
            steps=(
                Step(title="Find the second call and start it", app=APP_FIELD, where="Today → SC-0002 (Burst pipe)", endpoint="field.today",
                     do="After the office sends you SC-0002 (Contractor module 18, deficiencies), press Start this job",
                     expect="SC-0002 shows on Today and, once started, offers Note it. SC-0001 is not used: it is finished.",
                     if_wrong="SC-0002 missing? The office has not assigned it to you yet. Call the office."),
                Step(title="Note it", app=APP_FIELD, where="Today → your call", endpoint="field.today",
                     do="Type what is left to put right and press Note it", enter="Cover plate not fitted",
                     expect="It shows on your call as open, and the office can see it. Pressing twice does not add it twice.",
                     if_wrong="No box? Start the call first, or it is already closed."),
                Step(title="Mark it fixed", app=APP_FIELD, where="Today → your call",
                     do="Press Fixed beside the item once you have done it", expect="The item shows fixed.",
                     if_wrong="No Fixed button? The call is not yours any more; ask the office."),
                Step(title="Work done", app=APP_FIELD, where="Today → your call", do="Press Work done: ask customer to confirm",
                     expect="The call moves to Waiting for the customer. The office closes it once nothing is open.",
                     if_wrong="Button missing? Start the call first."),
            ),
            exercise="After the office sends you SC-0002, on a phone-sized window: start it, note one thing left, mark it fixed, then "
                     "press Work done. Do not use SC-0001; it was finished in the lesson before.",
        ),
    ),
)

MODULES = (C18, F10)

UAT_CASES = (
    UatCase(key="uat-c18-quote-to-paid", pathway=PATHWAY_CONTRACTOR, module_key="c18", title="Quick quote to paid invoice",
            start="Service calls → Quick quotes", action="Quote, send, accept on the customer page, make the call, approve the technician's "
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
    UatCase(key="uat-c18-deficiencies", pathway=PATHWAY_CONTRACTOR, module_key="c18", title="Deficiencies hold the close-out",
            start="Service calls → the call", action="Note two deficiencies, fix one, leave one with a reason, then close out.",
            expected="Close out refuses while one is open and works when none is; a reason is required to leave one.", roles=ROLES),
    UatCase(key="uat-c18-holdback", pathway=PATHWAY_CONTRACTOR, module_key="c18", title="Release and undo a holdback",
            start="Time & Money → Invoices → the invoice", action="Release the holdback, check the amount due, undo it with a reason.",
            expected="Release makes it due now; undo puts it back; each is in the invoice history; nothing releases by itself.", roles=ROLES),
    UatCase(key="uat-c18-day-one-trades", pathway=PATHWAY_CONTRACTOR, module_key="c18", title="Day one for four trades",
            start="Service calls → Quick quotes", action="Add starter prices, quote from the menu, save a plan, send a reminder.",
            expected="Prices appear only for the company's trades; one call per plan per date; one reminder per invoice.", roles=ROLES),
    UatCase(key="uat-f10-deficiencies", pathway=PATHWAY_FIELD_CREW, module_key="f10", title="Note and fix what is left on a call",
            start="Field → Today", action="Note one thing left, mark it fixed, press Work done.",
            expected="The item shows open, then fixed; no money amount appears anywhere.", roles=(ROLE_FIELD,)),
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
