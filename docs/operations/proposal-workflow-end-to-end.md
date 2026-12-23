# Estimate to signed proposal to scheduling: the one workflow (23 Dec 2026)

Joel's instruction: build it once, wire it end to end, keep it in the repository. This is the system of record for it.

1. **Estimate emailed to the owner for approval.** On the estimate version page the office presses *Email <owner> for
   approval*. The owner gets a CaliSIGN link with the project P&L attached
   (`app/services/estimate_review_flow.py`, `EstimateApprovalRequest`, migration `g6e9f2b5c8d0`).
2. **The owner approves the estimate.** Approval signs the estimate off as the approver (locks the pricing) and builds the
   proposal automatically; Ben and Joel are emailed that the proposal is ready for review
   (`on_internal_approval_executed`, `TEMPLATE_PROPOSAL_AWAITING_APPROVAL`).
3. **The proposal PDF** is the navy design in `app/services/proposal_pdf_navy.py` (cover, scope pages, estimate summary,
   commercial terms, and a final sign-off page telling the client how to accept). One generator serves the office copy
   (every page marked OFFICE COPY while not issued), Ben's approval of the customer estimate, and the client's copy.
4. **Ben approves the proposal** (the customer-estimate approval on CaliSIGN) and presses *Send for signature (CaliSIGN)*
   on the proposal page (`app/services/quotation_signing.py`, `POST /proposals/<id>/send-for-signature`). One action
   creates the signing request from the exact bytes Ben approved, approves it, and emails the client the secure link.
5. **The client signs on CaliSIGN.** The signing page asks *When will you be ready to start?* with the branded calendar
   (`static/js/start-date-picker.js`). The date is required, not in the past, and is the date the project will be ready for
   Brayman to start, not a start date: Ben schedules afterwards. It is kept on the signer
   (`signing_participants.requested_start_date`, migration `h7f0a3c6d9e1`).
6. **A signature is the acceptance.** The signed copy is filed in Documents and queued for the Sync archive, the proposal
   is Accepted, the contract is generated, and the client is emailed the executed PDF.
7. **Ben and Joel are told to schedule the project.** `send_accepted_alert` emails them with the schedule and draft
   contract links and the date the project will be ready to start; the project stays an Outstanding Action until it has
   dates (`app/services/needs_attention.py`). Ben confirms the start date to the client afterwards
   (`start_date_confirmation`).

Release: the governed gate on the Mac, then Joel's `MIGRATE` for `g6e9f2b5c8d0` and `h7f0a3c6d9e1` (and `f5d8e1a4b7c9` if
the live database does not have it yet). Production does not migrate on deploy; Practice does.
