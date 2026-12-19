# Handing a signing link over by hand (copy or group text)

Added 19 Dec 2026 (Joel). Email can fail (for example the mail service refusing a new account, code 412). Office staff never
have to wait for it.

- **Get link to copy or text** (CaliSIGN panel on a change order, when it is awaiting signature) makes a fresh customer link
  and sends **no email**. The previous link stops working. The history records "link shared by hand, no email".
- When the last email did not reach the customer, the panel shows a red "The email did not reach the customer" box with this
  button in front.
- The link then appears with **Copy link** and **Text it (group)**. Text opens Messages with the note written and the
  customer's phone (from the project's customer record) in the To line.
- **Group text:** the box "Also in the group text" adds more numbers (the approver, Ben, the boss). They are remembered on that
  device. A company-wide default list can be set with the environment variable `CO_TEXT_GROUP_NUMBERS`
  (comma-separated). iPhone and Mac Messages make one group chat; some Android apps send separate texts.
- Nothing is tied to one user: the recipient and the note come from the signing request and its project's customer.
- No SMS provider is involved; the text is sent from the person's own phone, so there is no cost and no new account.
- Anyone with the link can open the signing page, so it goes only to the customer.

Code: `resend_customer_invitation(..., send_email=False)`, route `signing_office.share_link`
(`POST /signing-requests/<id>/link`), `calisign_sms_recipients`, `app/static/js/calisign.js`.
Tests: `tests/test_co_share_link.py`.
