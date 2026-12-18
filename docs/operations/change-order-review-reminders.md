# Change orders waiting for Ben: banner, reminders, red flag, hold (18 Dec 2026)

Owner instruction (Joel): the banner must say "Emailed to Ben for Review and Approval - waiting for Ben". If Ben has not
approved in 2 days he is reminded every 2 days until done, and the change order is red in Needs Attention.

## What happens

- A change order is **waiting for Ben** when a review email went to him, the change order is Draft / Pending Approval /
  Approved, and no CaliSIGN request for it is Sent, Signed or Executed. Ben "approves" by pressing Send on the review link.
- The change order page shows "Emailed to Ben for Review and Approval - waiting for Ben" (second email onward:
  "Re-emailed ..."), with time, sender and days waiting.
- `send_due_review_reminders` (app/services/change_order_review.py) emails Ben again when the last email is at least
  `CO_REVIEW_REMINDER_DAYS` old (default 2; 0 turns it off). Each reminder is a History entry
  ("Reminder emailed to Ben ...") and the email is headed "Reminder".
- Needs Attention (provider `co_review_waiting`): one item per waiting change order, amber on days 0-1, **red from day 2**.
  Ben sees "waiting for your review and approval"; others see "waiting for Ben".
- **On hold**: the "Put on hold" button on the banner stops reminders and the red item (stored in the change order's
  metadata file, no migration). "Take off hold" resumes them.

## Running it

- Hosted: set `CO_REMINDERS_AUTORUN=1` on the web service. A daemon thread checks hourly (first check after a minute;
  `CO_REMINDERS_CHECK_SECONDS` to change) and also runs the customer signing reminders, which stay off unless
  `CO_SIGNING_REMINDER_DAYS` is set. It never starts under tests. A Render cron job cannot be used because the SQLite
  database is on the web service's disk.
- By hand: `flask co-review send-reminders` (prints `sent= failed= held= off=`).

## Tests

`tests/test_change_order_review_reminders.py`, plus the wording check in `tests/test_change_order_review_workflow.py`.
