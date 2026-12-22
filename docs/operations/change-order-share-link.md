# Handing a signing link over by hand (copy or group text)

Added 19 Dec 2026 (Joel). Email can fail (for example the mail service refusing a new account, code 412). Office staff never
have to wait for it.

- **Get link to copy or text** (CaliSIGN panel on a change order, when it is awaiting signature) shows the customer link
  and sends **no email**. A link already sent keeps working (PR #73, 21 Dec 2026; a request sent before that change gets
  one new link the first time). To stop a link, void the request. The history records "link shared by hand, no email".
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

## Office alert when a customer signs or declines (19 Dec 2026)

When a customer signs (or declines) a change order or contract, the office is emailed straight away: "<customer> signed
<document> - your countersignature is needed" (or "DECLINED"), with a link to the record. Recipients: `CO_SIGNING_ALERT_EMAILS`
(optional), the company's document-copy list (`OUTGOING_DOCUMENT_CC`) and the change-order reviewer, duplicates dropped, so
Joel and Ben both get it with no new setting. A failing mail service never undoes the signature. Text alerts will use the
existing text-message service (`app/services/text_messages.py`) once Twilio is connected and the person has consented.
Code: `send_signing_alert`, `signing_alert_recipients` in `app/services/signing_mail.py`. Tests: `tests/test_signing_alert.py`.

## Group text format (19 Dec 2026)
Apple Messages (iPhone, iPad, Mac) drops every number after the first in `sms:a,b`, so Ben vanished from the chat. The page
now builds `sms://open?addresses=a,b/&body=...` on Apple devices and the standard `sms:a,b?&body=` elsewhere
(`app/static/js/calisign.js`). The customer's number is always first and the Text button stays off until it is filled in.

People are added with a name and number and **Add this number** (or Enter); each shows as a chip with an x to remove it, and a
"This text goes to:" line lists everyone. A number typed but not yet added is added when Text is pressed.

## Confirm the group before any text (19 Dec 2026, Joel)
The panel shows **Group chat members**: the customer (name and number), everyone added, and the sender ("you, sending";
Messages adds the sender, so their number is not put in the link). **Text it (group)** stays off until **Confirm group** is
pressed. Any change (the customer's number, adding or removing someone) cancels the confirmation. A number typed but not
yet added is added to the list when Confirm is pressed, and the group is NOT confirmed until the list has been seen.

## Company group list (19 Dec 2026)
`CO_TEXT_GROUP_NUMBERS` is the company's standing group for signing texts, written `Name=number` and comma-separated, for
example `Joel Brayman=613 867 6928, Ben Brayman=613 668 5921`. Whoever is logged in is left out of their own text (Messages adds the
sender): Joel sending includes Ben, Ben sending includes Joel. A sender matches an entry by the same full name, or a one-word
user name equal to the entry's first name; nothing looser. Each member is listed (as "company group") in the Group chat
members box before the group is confirmed. Code: `sms_default_people`, `sms_recipients` in `app/services/calisign.py`.
