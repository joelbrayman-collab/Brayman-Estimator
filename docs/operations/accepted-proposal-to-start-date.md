# Accepted proposal to client start date (Joel, 21 Dec 2026)

1. The client accepts on the proposal link and must pick a start date (calendar pop-up, no past dates). It is stored on the acceptance (`requested_start_date`, migration `f5d8e1a4b7c9`).
2. Cali generates the draft contract and emails Ben and Joel (`PROPOSAL_ACCEPTED_ALERT`) with "Schedule this project" and "Review the draft contract". Outstanding Action `accepted_proposal_to_schedule` stays until the project has a scheduled item.
3. When the project has a confirmed date, nothing goes to the client by itself. Outstanding Action `start_date_to_confirm` ("Confirm the start date and send it to the client") opens `schedule.confirm_start_date`; Ben presses the button and the branded `START_DATE_CONFIRMATION` email goes to the client (office copy via `OUTGOING_DOCUMENT_CC`). It stays on his list until sent. If the earliest confirmed date later moves, it reappears and the email says the date has changed. One email per date.
4. Code: `app/services/start_date_confirmation.py` (`pending_start_date`, `send_start_date_to_client`). Tests: `tests/test_start_date_confirmation.py`, `tests/test_proposal_accepted_alert.py`.
