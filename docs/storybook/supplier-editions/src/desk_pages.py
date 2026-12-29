"""Pages added to the current Storybook sources on 28 Dec 2026 (V2-006). Plain text and cards only: no screen, photograph or
artwork is added or invented, so the books need no new input to carry them. Every statement is a screen or message that exists in
the application on the same branch; tests/test_v2_storybook_source.py checks them against the application's own text.

This module imports nothing from deck.py, so it can be tested without the session's photographs, screens and WOFF2 fonts.
The caller passes the folio (the page footer) and the escape function."""
from html import escape as E

# Messages quoted word for word from the application (checked by the test).
QUOTED = {
    "approve": "Approve Estimate",
    "view": "View Estimate",
    "live_pl": "Live P&L",
    "email_for_approval": "for approval</button>",
    "corrected": "Approved time corrected. The original entry is kept.",
    "not_time": "Not reminder time",
    "no_texts": "Texts not switched on",
    "reused": "This form was already saved, and you have changed it since.",
    "stale": "The quote settings were changed since you opened this page, so this save was not made and the newer settings were kept.",
    "other_file": "This page was already used to load a different file. Nothing was changed.",
}

TAG = '<span class="tag">Text only: no screen shown</span>'


def _cards(items, cols):
    return f'<div class="cards c{cols}">' + "".join(f'<div class="card"><h4>{E(a)}</h4><p>{E(b)}</p></div>' for a, b in items) + "</div>"


def contractor_estimate_page(folio):
    items = [
        ("View Estimate", "Open the detailed estimate in a new tab. Check the quantities and prices for this version. Close the tab to return to the decision. Looking sends nothing."),
        ("View Project P&L", "Compare materials, labour and subcontract costs with revenue before tax. Check for profit already included in a quote before adding margin. The Live P&L updates as you edit the working estimate."),
        ("Approve Estimate", "Approve only after checking the figures. Approval locks this version. Field-only users do not see project economics."),
        ("Email for approval", "On the estimate version page, check the name on the approval button. It sends the reviewer the approval link with the project P&L attached."),
    ]
    return f'''<div class="pad"><div class="kicker">Chapter 09 · Before you approve</div>
<h2>Check the work and the expected profit before approving.</h2>
<p class="lede" style="margin-bottom:calc(var(--u)*1.2)">Open both views from the decision panel for the same estimate version.</p>
{_cards(items, 2)}
<p class="small" style="margin-top:calc(var(--u)*1)">On an eligible issued proposal, choose Send Reminder. Check recipients and edit the subject and message. Choose Close to cancel or Send once for a personal follow-up. {TAG}</p>
{folio}</div>'''


def contractor_day_page(folio):
    items = [
        ("Office or Field, one timekeeping", "The crew send time from Field Today (Enter time). You record your own on a project (Record time). Both wait in the same Approve time list, and nothing counts as labour until it is approved."),
        ("Return, or correct", "Return a wrong entry with a reason and the worker fixes it and sends it again. Correct an approved entry and you are told the original entry is kept: the old one shows as Replaced, and its History keeps every step. Nothing is deleted."),
        ("An old page does nothing harmful", "Send from a page opened before the office returned the time again, and the page says so and changes nothing. A calendar appointment saved or cancelled keeps you on the same view and the same project."),
        ("End-of-day reminders", "One reminder a day for each person, in the app, with a text only when the person chose it and agreed and texting is switched on. The company’s own reminder time and latest time run beside the automatic job, so a custom time never doubles a reminder."),
    ]
    return f'''<div class="pad"><div class="kicker">Chapter 11 · Organize the crew · The end of the day</div>
<h2>Time goes in once, is fixed in the open, and the day is closed with one reminder.</h2>
{_cards(items, 2)}
<div class="pull" style="margin-top:auto">Nothing is overwritten. A correction is a new entry beside the original, so what was approved stays on the record.<small>The record</small></div>
<p class="small" style="margin-top:calc(var(--u)*1)">{TAG}</p>
{folio}</div>'''


def supplier_desk_page(folio, store="the store", desk="the quoting desk"):
    """Supplier-neutral by default; the BMR and KBC books pass their own words."""
    items = [
        ("A walk-in, quoted in one sitting", f"Start the quotation for a customer at the counter, and price the building from its sketch, doors and floor. One press makes one draft and one customer. If the reply is lost and the page sends the same form again, {desk} gets the quotation already made, not a second one."),
        ("Quick Quote and the standard building", "Price this building, or save a building you price often as a standard, and the same rule holds: one save for one submission. Open the page again to make another on purpose."),
        ("A changed form is not saved twice", "If something was changed after the form was saved, the page says so, keeps what was typed, and lets you choose: save it as another one, or open the one already saved."),
        ("The price file", f"{store[:1].upper() + store[1:]} loads its prices from a file. A page that has already loaded a file does nothing a second time, so an old file arriving late never puts an old price back. Loading the same file again on purpose starts from a freshly opened page."),
        ("Quote settings", "Tax, delivery and terms are saved on the settings page. If someone saved newer settings while another tab was open, the older tab’s save is refused and the newer settings are kept: nothing is quietly put back."),
        ("What is not shown", "No store price, cost or contractor information is added by any of this. These are corrections to how a desk saves, and every screen in this book is a synthetic one."),
    ]
    return f'''<div class="pad"><div class="kicker">At the desk · Day to day</div>
<h2>A quote is saved once, and never over newer work.</h2>
<p class="lede" style="margin-bottom:calc(var(--u)*1.2)">The desk works at a counter, on a slow connection, with several people. {E(desk[:1].upper() + desk[1:])} is built so a repeated press, an old tab or a late file cannot spoil what has been done.</p>
{_cards(items, 3)}
<p class="small" style="margin-top:calc(var(--u)*1)">Nothing on this page changes the economics worksheet or any supplier branding. {TAG}</p>
{folio}</div>'''
