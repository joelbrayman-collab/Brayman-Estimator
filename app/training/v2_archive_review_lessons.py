"""Contractor module 19: where older versions go (the project Archive) and what to do when a reviewer says no (V2-006, 27 Dec 2026).
Kept apart so it merges cleanly; attached once in content._load. Every button and heading named here is on the real page
(tests/test_v2_archive_review_lessons.py reads the templates). Synthetic practice data only; email is captured, never sent."""
from __future__ import annotations

from app.models.training import PATHWAY_CONTRACTOR, ROLE_OFFICE, ROLE_OWNER
from app.training.content import APP_OFFICE, Lesson, Module, Step, UatCase

ROLES = (ROLE_OWNER, ROLE_OFFICE)

C19 = Module(
    key="c19", pathway=PATHWAY_CONTRACTOR, number=19, title="Older versions and estimate reviews",
    summary="Find the older versions of an estimate or proposal in the project Archive, and send an estimate for a fresh review when "
            "the reviewer declined it, it was voided, or the link ran out. Email stays captured on the training site.",
    roles=ROLES,
    lessons=(
        Lesson(
            key="c19-project-archive", title="Find an older version in the project Archive",
            what="See where old estimate revisions and earlier uploads go, and open one without losing the current version.",
            why="When revision 9 arrives, revision 8 must not clutter the job or vanish. It moves to Archive in the list, and nothing "
                "is deleted or changed. Options, change orders, purchase orders, invoices and signed documents are separate: they "
                "never go to Archive just because a newer one exists.",
            steps=(
                Step(title="Open the project's documents", app=APP_OFFICE, where="Projects → the project → Project Documents",
                     endpoint="projects.list_projects",
                     do="Scroll to Project Documents and read the group headings",
                     expect="The current documents are listed in their groups. The last group is Archive, with how many it holds.",
                     if_wrong="No Project Documents list? The job has no documents yet. Add one first."),
                Step(title="Read what is in Archive", app=APP_OFFICE, where="Project Documents → Archive",
                     do="Open the Archive group and find the older estimate revision (for example R8 when R9 is current)",
                     expect="Only older versions of the same estimate, proposal, drawing or schedule are here. The newest one stays in its own group. "
                            "Empty? The page says Nothing archived yet. When a newer version is added, the old one moves here.",
                     if_wrong="An older version is missing? Only titles with a revision number such as R8, REV 8 or v8 are matched."),
                Step(title="Open the older version", app=APP_OFFICE, where="Archive → the document title",
                     do="Press the document's title", expect="The same file opens, byte for byte. Looking at it changes nothing.",
                     if_wrong="Page says you cannot open it? That document belongs to another company or is office-only."),
                Step(title="See it in the folder and the zip", app=APP_OFFICE, where="The project → Documents folder",
                     do="Open the folder and look for Archive, then press Download folder (zip)",
                     expect="Archive is a folder beside the others, and the zip has it too. Nothing was moved on disk.",
                     if_wrong="Zip is missing Archive? It is only there when something is archived."),
            ),
            exercise="On the training project with two revisions of one estimate (R8 and R9): find R8 in Archive, open it, "
                     "check that R9 and the signed contract are still in their own groups, then download the zip.",
        ),
        Lesson(
            key="c19-reviewer-retry", title="When a reviewer declines, voids or lets the link run out",
            what="Withdraw a review you sent by mistake, read why an estimate approval ended, and email it again for a fresh review.",
            why="You can withdraw a review yourself (Withdraw review request, for an authorized office member), the reviewer can decline, "
                "and a link that is not used runs out by itself. Each one ends the review: the page says so and nothing is approved. "
                "The old link never works again. If you change the price after sending, the old approval is not used either. You send a "
                "new one, and it is approved once, as one proposal.",
            steps=(
                Step(title="Email the estimate for approval", app=APP_OFFICE, where="The estimate version → Email (name) for approval",
                     endpoint="estimates.list_estimates",
                     do="Pick the reviewer if asked, then press Email (name) for approval",
                     expect="The page says Waiting on (name) to approve. The email shows Captured, not sent on the training site.",
                     if_wrong="No button? The estimate has no priced version, or it is already signed off."),
                Step(title="Withdraw it if you sent it by mistake", app=APP_OFFICE, where="The estimate version (or Review Pricing) → Withdraw review request",
                     do="Type why in the box beside Withdraw review request, then press it",
                     expect="The page stops saying Waiting and says the approval link was voided and nothing was approved. The old link signs nothing. "
                            "A reason is required, and only someone who may send the approval sees the button.",
                     if_wrong="No button? The review is over already, or you may not manage it. Ask the owner."),
                Step(title="The reviewer declines", app=APP_OFFICE, where="The link in the captured email → Decline",
                     do="Open the link on a phone-sized window and press Decline",
                     expect="The reviewer sees that nothing was signed. Back in the office page, Waiting is gone.",
                     if_wrong="Still Waiting? Refresh the estimate page; it brings the answer in when it opens."),
                Step(title="Read what happened", app=APP_OFFICE, where="The estimate version",
                     do="Read the line at the top of the actions",
                     expect="It names who declined and when and says Nothing was approved or locked. Email it again when you want a fresh review; "
                            "the old link stays closed. A link you withdrew says it was voided; one that ran out before it was used says so too, with no button "
                            "pressed by anyone. If you changed the price after sending, it says the estimate changed and the approval was not used.",
                     if_wrong="The page says the estimate changed after it was sent? You edited the price. Finish the pricing and send it again."),
                Step(title="Send a fresh review", app=APP_OFFICE, where="The estimate version → Email (name) for approval",
                     do="Press Email (name) for approval again",
                     expect="A new link goes to the reviewer and the page says Waiting on them again. The old link still says nothing was signed.",
                     if_wrong="Button missing? A review is still waiting. Void it first, or wait for the answer."),
                Step(title="Approve it once", app=APP_OFFICE, where="The new link → Sign & Accept",
                     do="Open the new link and press Sign & Accept",
                     expect="The estimate shows approved. Pressing the same link again says it has already been signed; nothing is approved twice.",
                     if_wrong="Page says nothing was signed? You opened the old link. Use the newest email."),
            ),
            exercise="Email the training estimate to the internal reviewer, decline it from the link, read the message, send it again, "
                     "try the old link, then approve with the new one.",
        ),
    ),
)

MODULES = (C19,)

UAT_CASES = (
    UatCase(key="uat-c19-archive", pathway=PATHWAY_CONTRACTOR, module_key="c19", title="Older versions go to the project Archive",
            start="Projects → the project → Project Documents", action="Add a second revision of an estimate, then look at Archive, the folder and the zip.",
            expected="The older revision is in Archive; the current one, signed documents and invoices stay where they were; the file opens unchanged.",
            roles=ROLES),
    UatCase(key="uat-c19-reviewer-retry", pathway=PATHWAY_CONTRACTOR, module_key="c19", title="Decline, then a fresh review",
            start="Estimate version → Email for approval", action="Withdraw one review, decline another from its link, change the price after a third was sent, then send again each time, try the old link, approve with the newest.",
            expected="The page stops saying Waiting after a withdrawal or decline; the old link signs nothing; a price change says the approval was not used; the newest link approves exactly once as one proposal.",
            roles=ROLES),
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
