"""Contractor module 21 and a Field Crew module 5 lesson: a supplier invitation after the sign-in is removed (Office), and an older phone
page after the office returned time again (Field). Practical correction steps, synthetic practice only; nothing is sent.
Attached once in content._load. Every message and control named here is on the real page or in the real service
(tests/test_v2_supplier_field_lessons.py)."""
from __future__ import annotations

from app.models.training import (
    PATHWAY_CONTRACTOR, PATHWAY_FIELD_CREW, PATHWAY_SUPPLIER, ROLE_FIELD, ROLE_OFFICE, ROLE_OWNER, ROLE_PRO_DESK,
    ROLE_SUPPLIER_ADMIN, ROLE_SUPPLIER_OWNER,
)
from app.training.content import APP_FIELD, APP_OFFICE, APP_PRO_DESK, APP_SUPPLIER, Lesson, Module, Step, UatCase

ROLES = (ROLE_OWNER, ROLE_OFFICE)

C21 = Module(
    key="c21", pathway=PATHWAY_CONTRACTOR, number=21, title="Supplier sign-ins: invite, send a new link, remove",
    summary="Give a store person a Supplier Hub sign-in, send them a link, and take the sign-in away again. When you remove the "
            "person's last way in, every link sent before the removal stops working at once, so it cannot be used to choose a password "
            "afterwards. A person who still has another sign-in keeps their links.",
    roles=ROLES,
    lessons=(
        Lesson(
            key="c21-supplier-sign-in", title="Give a store person a sign-in, and remove it",
            what="Give a store person a Supplier Hub sign-in, send the link, remove the sign-in, and bring the person back with a new link.",
            why="A link is a way in. When you remove the last access a person has, every link you sent them must stop working, and only an "
                "explicit new sign-in and a new link bring them back. If they have another store or an office sign-in, those keep working.",
            steps=(
                Step(title="Give the sign-in", app=APP_OFFICE, where="Suppliers → the supplier account", endpoint="supplier_office.suppliers",
                     do="Type the person's name and email and press Give Supplier Hub sign-in",
                     expect="You see a line that the person can now sign in once they choose a password, and a one-time link you can copy or text.",
                     if_wrong="The email belongs to an office user? A person cannot be both office and supplier. Use a different email."),
                Step(title="Remove the sign-in", app=APP_OFFICE, where="Suppliers → the person's line",
                     do="Press Remove sign-in",
                     expect="The line says removed and you see Supplier sign-in removed.",
                     if_wrong="No Remove sign-in button? It only shows while the person can sign in."),
                Step(title="Check the old link", app=APP_OFFICE, where="Your own phone or a private window",
                     do="Open the link you sent before the removal",
                     expect="The page says Reset link unavailable: This password reset link is invalid or has expired. Request a new password reset link. A password form that was already open also refuses to save, and the password does not change.",
                     if_wrong="The old link still lets someone choose a password? Stop and write it under My notes and feedback."),
                Step(title="Bring the person back", app=APP_OFFICE, where="Suppliers → the supplier account",
                     do="Press Give Supplier Hub sign-in again with the same email, then send the new link",
                     expect="The person can sign in once they choose a password with the NEW link. The old link stays unavailable.",
                     if_wrong="The person has another store with you? Removing one store does not cancel their links for the other."),
            ),
            exercise="On the training site give a store person a sign-in, copy the link, remove the sign-in, open the link and read the "
                     "page, then give the sign-in again and use the new link.",
        ),
    ),
)

C09_LESSON = (
    Lesson(
        key="c09-view-estimate-pl", title="View the estimate and read the Live P&L before you approve",
        what="Check this version’s detailed estimate, costs and expected profit before you press Approve Estimate.",
        why="Approving confirms the costs and prices the job. Looking first costs nothing and changes nothing.",
        roles=ROLES,
        steps=(
            Step(title="Open the estimate review", app=APP_OFFICE, where="Estimator → the project → Pricing",
                 do="Open the project's pricing review for an estimate that is waiting for your decision",
                 expect="Your decision shows the Customer total including HST. Use View Project P&L to check labour, materials and embedded profit before adding margin.",
                 if_wrong="No Approve button? Costing is not approved yet, or someone else is the approver: use the estimate version page and Email the approver for approval."),
            Step(title="Press View Estimate", app=APP_OFFICE, where="Your decision → View Estimate",
                 do="Press View Estimate, read it, then close the new tab",
                 expect="The detailed estimate for this version opens in a new tab. Back on the review nothing has changed and nothing was sent.",
                 if_wrong="Nothing opened? Allow pop-ups for CalibraytAI, then press it again."),
            Step(title="Read the Live P&L", app=APP_OFFICE, where="Live P&L — change it on the fly",
                 do="Read revenue, margin and profit. Change By others, a client budget, a pass-through at cost or the crew and watch it recalculate",
                 expect="The figures change as you change them. Saving re-prices the working version only: an approved or sent version never changes.",
                 if_wrong="No Live P&L card? Your sign-in may not be allowed to see project economics. Ask the owner."),
            Step(title="Approve, or ask the approver", app=APP_OFFICE, where="The estimate version page",
                 do="Press Approve Estimate if you are the approver. If not, press Email (the approver's first name) for approval",
                 expect="The owner is emailed the estimate with its project P&L attached. When they approve, the pricing locks and the proposal is built.",
                 if_wrong="Nobody to email? Add an owner or approver under Admin → People & Access."),
        ),
        exercise="On the Harbour Lane estimate, press View Estimate, change By others on the Live P&L and watch the profit move, then close without saving.",
    ),
)

F05_LESSON = (
        Lesson(
            key="f05-returned-again", title="The older page will not send",
            what="Fix and send time again when the office has returned it more than once.",
            why="Sending the hours from an older page could put back hours the office already corrected. You are asked to look at what the office asked for now.",
            steps=(
                Step(title="You are told the page is old", app=APP_FIELD, where="Time → Send time",
                     do="Send time from a page you opened earlier, after the office returned it again",
                     expect="The page says: This time was returned again or changed since you opened it. Open it again from My time to see what the office asked for. Nothing was sent.",
                     if_wrong="It said Time sent again for approval and the hours are the old ones? Tell the office straight away."),
                Step(title="Open it again", app=APP_FIELD, where="My time → the Returned entry", endpoint="field.my_time",
                     do="Tap Fix and send again on the entry",
                     expect="The newest reason shows at the top and your entry is filled in.",
                     if_wrong="No Fix and send again button? The office may already have approved it."),
                Step(title="Send it", app=APP_FIELD, where="Time", do="Change what the reason says and tap Send time",
                     expect="Time sent again for approval. My time shows it as Submitted.",
                     if_wrong="Still told the page is old? Pull down to refresh My time and open the entry again."),
            ),
            exercise="When the trainer returns your Harbour Lane time twice, open the first return, wait for the second, then try to send from the first page. Then open it again from My time.",
        ),
)

SUPPLIER_ROLES = (ROLE_SUPPLIER_OWNER, ROLE_SUPPLIER_ADMIN, ROLE_PRO_DESK)
from app.services import supplier_pro_desk as _P  # noqa: E402  the exact messages the pages show

DESK = "Supplier Hub → your store's page → PRO Desk quotations"

S12 = Module(
    key="s12", pathway=PATHWAY_SUPPLIER, number=12, title="PRO Desk: a form sent twice, and a page that is out of date",
    summary="What happens when the PRO Desk reply is lost and the page sends the same form again, when you press a button again after "
            "changing something, when an old price file arrives late, and when the quote settings changed under you.",
    roles=SUPPLIER_ROLES,
    lessons=(
        Lesson(
            key="s12-pro-desk-retries", title="Saved once, and never over newer work",
            what="Know that a walk-in, a Quick Quote, a standard building and a price file save once, and what to do when the page says "
                 "it is out of date.",
            why="A slow connection can send the same form twice. The PRO Desk keeps one record, and it never puts old prices, old tax "
                "or old delivery back over newer ones.",
            roles=SUPPLIER_ROLES,
            steps=(
                Step(title="A lost reply sends the form again", app=APP_PRO_DESK, where=DESK + " → Start a quotation", endpoint="supplier_pro_desk.new_quote",
                     do="Fill in the walk-in customer and press the button. If the page did not answer, press it again once",
                     expect="One quotation and one customer. The second press opens the quotation already made.",
                     if_wrong="Two quotations or two customers for one walk-in? Write it under My notes and feedback."),
                Step(title="Change something, then press again", app=APP_PRO_DESK, where="The same page, after it saved",
                     do="Press Back, change the customer's name, press the button again",
                     expect="You are told: " + _P.REUSED_FORM,
                     if_wrong="Your changes are gone? Type them again on the fresh form; nothing saved was changed."),
                Step(title="Load a price file", app=APP_SUPPLIER, where=DESK + " → Price file", endpoint="supplier_pro_desk.prices",
                     do="Load a price file. To load the same file again on purpose, open the Price file page again first",
                     expect="A page that already loaded a file does nothing a second time, so an old file arriving late never puts an old price back. "
                            "A different file on the same page says: This page was already used to load a different file. Nothing was changed.",
                     if_wrong="The wrong file loaded last? Load the right file from a freshly opened Price file page; the newest price in effect is used."),
                Step(title="Quote settings changed under you", app=APP_SUPPLIER, where=DESK + " → Quote settings", endpoint="supplier_pro_desk.settings",
                     do="Open Quote settings in two tabs, save a new tax rate in one, then save only the terms in the older tab",
                     expect=_P.STALE_SETTINGS,
                     if_wrong="Your older tab changed the tax back? Stop and write it under My notes and feedback."),
            ),
            exercise="On the training supplier, press Start a quotation twice with the same page, then change the name and press again; load a "
                     "price file twice from one page; and save the quote settings from an older tab.",
        ),
    ),
)

MODULES = (C21, S12)

UAT_CASES = (
    UatCase(key="uat-c21-supplier-sign-in", pathway=PATHWAY_CONTRACTOR, module_key="c21", title="Remove a supplier sign-in and its links",
            start="Suppliers → the supplier account", action="Give a sign-in, copy the link, remove the sign-in, open the link, give the sign-in again and use the new link.",
            expected="The old link says Reset link unavailable and changes no password; the new link works; removing one store leaves another store's links alone.",
            roles=ROLES),
    UatCase(key="uat-s12-pro-desk-retries", pathway=PATHWAY_SUPPLIER, module_key="s12", title="A form sent twice and an old settings page",
            start=DESK, action="Start a quotation twice from one page, change the name and press again, load a price file twice from one page, "
                               "and save the quote settings from an older tab.",
            expected="One quotation and one customer; a notice with your changes kept; the second file load changes nothing; the older "
                     "settings save is refused and the newer settings stay.",
            roles=SUPPLIER_ROLES),
    UatCase(key="uat-c09-view-estimate-pl", pathway=PATHWAY_CONTRACTOR, module_key="c09", title="View the estimate and read the Live P&L",
            start="Estimator → the project → Pricing", action="Press View Estimate, read it, close the tab, then change By others on the Live P&L.",
            expected="The estimate opens in a new tab and nothing changes; the Live P&L recalculates; nothing is approved or sent.",
            roles=ROLES),
    UatCase(key="uat-f05-returned-again", pathway=PATHWAY_FIELD_CREW, module_key="f05", title="Send time from an older page",
            start="Field → My time", action="Have the office return the time twice, then send from the page opened after the first return.",
            expected="The older page sends nothing and says it was returned again; opening the entry from My time shows the new reason.",
            roles=(ROLE_FIELD,)),
)


def attach(modules, uat_cases):
    import dataclasses

    out = list(modules)
    # Field time lessons stay together in module 5 (tests/test_field_crew_training.py): the new lesson goes there, after returned time.
    for i, m in enumerate(out):
        if m.key == "f05" and all(l.key != "f05-returned-again" for l in m.lessons):
            lessons = list(m.lessons)
            at = next((j for j, l in enumerate(lessons) if l.key == "f05-returned-time"), len(lessons) - 1) + 1
            out[i] = dataclasses.replace(m, lessons=tuple(lessons[:at]) + F05_LESSON + tuple(lessons[at:]))
    for i, m in enumerate(out):
        if m.key == "c09" and all(l.key != "c09-view-estimate-pl" for l in m.lessons):
            lessons = list(m.lessons)
            at = next((j for j, l in enumerate(lessons) if l.key == "c09-pricing"), len(lessons) - 1) + 1
            out[i] = dataclasses.replace(m, lessons=tuple(lessons[:at]) + C09_LESSON + tuple(lessons[at:]))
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
