"""Contractor module 20: when a page on screen is older than the data (calendar appointments, crews, time review, banked hours and
hours policy). Practical correction steps for the messages the system shows when a second tab, an old phone page or a double press
would otherwise change something it should not. Synthetic practice only; nothing is sent. Attached once in content._load.

Every control and message named here is on the real page or in the real service (tests/test_v2_fresh_pages_lessons.py)."""
from __future__ import annotations

from app.models.training import PATHWAY_CONTRACTOR, ROLE_OFFICE, ROLE_OWNER
from app.training.content import APP_OFFICE, Lesson, Module, Step, UatCase

ROLES = (ROLE_OWNER, ROLE_OFFICE)

C20 = Module(
    key="c20", pathway=PATHWAY_CONTRACTOR, number=20, title="When a page is out of date: calendar, crews, time and banked hours",
    summary="Two people, or two tabs, can have the same page open. CalibraytAI never lets the older page overwrite or undo what the "
            "newer one saved. It tells you in plain words, and you open the page again and decide with what is really there.",
    roles=ROLES,
    lessons=(
        Lesson(
            key="c20-calendar-fresh", title="Appointments from two tabs, and a Save pressed twice",
            what="Edit and cancel an appointment that someone else changed, and add an appointment safely when a page is sent twice.",
            why="A second tab used to be able to wipe a place someone had just added, or cancel a meeting that had been moved. Now "
                "the older tab is stopped and nothing is lost.",
            steps=(
                Step(title="Open the same appointment twice", app=APP_OFFICE, where="Calendar → the appointment",
                     do="Open the appointment in two browser tabs. In the first tab add a Location and press Save",
                     expect="The first tab says Appointment saved.",
                     if_wrong="No Location box? Open the appointment itself, not the day list."),
                Step(title="Change it from the older tab", app=APP_OFFICE, where="The second (older) tab",
                     do="Change the title and press Save, or press Cancel this appointment",
                     expect="You are taken to the appointment again with: This appointment was changed since you opened it. Open it again to see the current details, then make your change. The Location is still there and the meeting is not cancelled.",
                     if_wrong="No message and the Location is gone? Do not carry on. Write it under My notes and feedback."),
                Step(title="Make your change from the fresh page", app=APP_OFFICE, where="The appointment, now reloaded",
                     do="Check what is there, make your change and press Save, or Cancel this appointment",
                     expect="It saves, or the appointment shows as cancelled once. Pressing Cancel again changes nothing.",
                     if_wrong="Still refused? Someone saved again while you were reading. Open it once more."),
                Step(title="Add an appointment, then press Back and save again", app=APP_OFFICE, where="Calendar → New appointment",
                     do="Add an appointment and press Save. Press your browser's Back button, change the title and press Save",
                     expect="You see: This form was already saved as an appointment, and you have changed it since. Nothing was lost: your changes are still in the form below. Press Save to add them as another appointment, or open the one already added to change it.",
                     if_wrong="Nothing happened and the first appointment kept the old title? That is correct: use the appointment itself to rename it."),
            ),
            exercise="On the training site add a client meeting, open it in two tabs, add a location in one, then try a title change and "
                     "Cancel this appointment from the other. Then press Back after adding a new appointment and change its title.",
        ),
        Lesson(
            key="c20-crews-retired", title="Retire a crew and record the days it already worked",
            what="Retire a crew and, when you need to, record past days on it.",
            why="A retired crew must not get new work. The days it already worked stay on the record, and a past day can be corrected.",
            steps=(
                Step(title="Retire the crew", app=APP_OFFICE, where="Company → Crews → the crew", endpoint="organization_crew.index",
                     do="Press Retire crew",
                     expect="The crew is retired. It can no longer be given new work.",
                     if_wrong="Not on the list? Open Crews and look for the crew's own page."),
                Step(title="Try to add someone from an older tab", app=APP_OFFICE, where="A crew page that was open before",
                     do="Choose a person, a first day of tomorrow and press the add button",
                     expect="You see: This crew has been retired, so nobody can be added to it from today on. You can still record days that have already passed by giving a last day before today. Nothing was added.",
                     if_wrong="It was added? Write it under My notes and feedback."),
                Step(title="Record days that already passed", app=APP_OFFICE, where="The retired crew's page",
                     do="Choose the person, a first day, and a Last day (required, before today). Press Record past days",
                     expect="The dates are saved and show in the table. The crew's past days now include that person.",
                     if_wrong="The date box will not take today or later on a retired crew: pick a day before today."),
            ),
            exercise="Retire a practice crew, open its page, then try adding a person for tomorrow, then record a past week on it.",
        ),
        Lesson(
            key="c20-time-banked-fresh", title="Time review and banked hours when someone else got there first",
            what="Approve, return or correct time, record time off and adjust banked hours from a page that is no longer current.",
            why="The hours you approve or take off must be the hours you saw. If anything moved, you are asked to look again.",
            steps=(
                Step(title="Approve or return from an older page", app=APP_OFFICE, where="Time review → the entry", endpoint="time_entry.review",
                     do="Open an entry. In another tab let the person resubmit different hours. Then press Approve or Return on the first tab",
                     expect="You see: This time was changed since you opened it. Open it again to see the current hours, then approve or return it. Nothing was approved.",
                     if_wrong="It approved the old hours? Write it under My notes and feedback."),
                Step(title="On the phone: send the returned time again", app=APP_OFFICE, where="The person's My time page",
                     do="If the office returned the time a second time, the older phone page says: This time was returned again or changed since you opened it. Open it again from My time to see what the office asked for.",
                     expect="The hours from the older page are not sent. The person opens the entry from My time and sends it again.",
                     if_wrong="Still the old reason? Pull to refresh My time and open the entry again."),
                Step(title="Record time off from a page that is not current", app=APP_OFFICE, where="Time → Banked hours → the person",
                     endpoint="payroll_time.banked_hours_index",
                     do="Press Record time off twice from the same page, or from a page that was open before someone else adjusted the balance",
                     expect="The hours come off once. The second press says: The banked hours for (the person's name) changed since you opened this page. Reload it to see the current balance, then make your change again. A reloaded page lets you record another.",
                     if_wrong="The balance dropped twice? Write it under My notes and feedback. Use Adjust to put it right with a reason."),
                Step(title="See what is in use and what is scheduled", app=APP_OFFICE, where="Time → Hours policy", endpoint="payroll_time.hours_policy",
                     do="Add a policy that starts in 14 days. Open the Hours policy page",
                     expect="In use now still shows today's rule. The new one is under Scheduled, not in use yet and the history table says Scheduled until its day.",
                     if_wrong="An older policy page says it changed? Open it again and save from there."),
            ),
            exercise="With two tabs on the training site, approve from the older one after a resubmission, press Record time off "
                     "twice, then add a policy starting in two weeks and read which one says In use now.",
        ),
    ),
)

MODULES = (C20,)

UAT_CASES = (
    UatCase(key="uat-c20-calendar", pathway=PATHWAY_CONTRACTOR, module_key="c20", title="Two tabs on one appointment",
            start="Calendar → the appointment", action="Open it twice, change the location in one, then change the title and cancel from the other.",
            expected="The older tab is told the appointment changed; the location stays; nothing is cancelled until the page is opened again.",
            roles=ROLES),
    UatCase(key="uat-c20-crews", pathway=PATHWAY_CONTRACTOR, module_key="c20", title="A retired crew and its past days",
            start="Company → Crews → the crew", action="Retire it, try to add a person from tomorrow, then record a week that has passed.",
            expected="Tomorrow is refused with a plain message; the past week is saved; the crew cannot be given new work.",
            roles=ROLES),
    UatCase(key="uat-c20-time", pathway=PATHWAY_CONTRACTOR, module_key="c20", title="Time review and banked hours from an older page",
            start="Time review → the entry", action="Resubmit different hours, then approve from the old page; press Record time off twice; add a future policy.",
            expected="The old page approves nothing; time off comes off once; the policy page separates In use now from Scheduled.",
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
