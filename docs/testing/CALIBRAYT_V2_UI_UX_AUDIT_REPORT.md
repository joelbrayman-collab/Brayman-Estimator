# CalibraytAI V2 user experience audit

**NOT READY FOR OWNER FIELD TESTING**

Working assessment, December 30, 2026. Combined revision `7e1bf4eeff30a4806f3a820a1bfe72176efc406b`, register through check 1127. These changes are local. Practice and Production last passed release 769 at `5bef7dc95`. A local result does not describe the hosted experience.

## Contractor experience

| Owner priority | What changed | Evidence worth inspecting |
|---|---|---|
| Simplicity | The quotation signing steps now include the start date. Selecting a missing date returns the signer to the calendar. | Compare before1080 and after1081 at 320 px. Cursor reproduced the corrected state in the combined check. |
| Elimination of clutter | The People and job links screen now shows short instructions for the user's access level. Help expands on demand. | Compare after933b/links-320.jpg with after1078/links-320.jpg and readonly-320.jpg. Cursor reproduced the corrected state in the combined check. |
| Minimal scrolling | The company checklist groups 18 steps by day. Its recorded phone height fell from 9,982 to 3,593 px. | after960b. Trade-first onboarding remains separate work. |
| Obvious purpose | Suggested labour rates identify their source and show hours per work unit. Approval remains separate from creating a suggestion. | after880b and after1070-suggestion880x. Cursor IV1070 independently passed 55 tests and four browser runs. |

## Coverage and limits

The [audit register](CALIBRAYT_V2_UI_UX_AUDIT_REGISTER.csv) has 450 entries. The local Flask inventory at `ceb70fc66` identified 429 GET routes. The register matches all 428 application GET routes after normalizing the Field Today endpoint. The remaining GET route serves static assets. Eleven additional entries cover recovery states and eleven cover rendered email. The inventory includes 401 POST-only routes and 126 routes accepting both GET and POST. Matching a route to a register entry does not establish that every action was performed.

The register records 410 corrected entries with scoped checks and 40 scoped passes. All 450 rows have a disposition. Historical failures and interim notes are retained. Reconcile prior pending notes against later results before final acceptance. Evidence directories are relative to the local synthetic UAT archive under uat/ux690. IV1075 reviewed existing evidence for estimates and guided workflows. Shared browser runs are counted once per workflow. Synthetic mail, simulated provider failures and offline adapters do not establish live delivery or provider behaviour.

The drawing measurement check used local PDF.js 5.4.296 through an adapter. The hosted CDN version 3.11.174 remains untested. Phone widths and emulation do not establish native device behaviour.

## Final 16 register entries

Codex and Cursor ran eight browser scripts separately on the same revision. All 323 recorded results matched after excluding elapsed time. These included ten email templates at four widths, quotation signing, embedded profit and estimate details, payroll recovery, platform company setup and login recovery. The 323 records include screen measurements and workflow assertions. They cover the last 16 register entries, not every end-to-end scenario.

Compare combined1127 and cursor-review-audit16/evidence/after-close1127-cursor-1798649020. Earlier signing failures showed five steps and a 21 px field. With the application, template and stylesheet checked against Git, both runs displayed six quotation steps and the date control met the 44 px minimum. Older results remain in the archive.

## Remaining decisions on readiness

1. Reconcile the separate supplier package cover follow-up and retain independent review notes.
2. Cross-check the eight workflows, trade coverage, company isolation and financial controls against the execution register. Distinguish live-only checks from internal test requirements.
3. Verify the combined build and preserve unresolved findings. Complete the interactive onboarding rehearsal and documentation review before inviting testers.
4. Package current before-and-after views, revision references, independent verdicts and explicit remaining limitations for the Owner.

## Combined local workflow sample

Codex ran isolated synthetic tests on b910fde84bd4cbc244427d00edc6c92bd3babfbb. The following map uses the execution register IDs. It describes the scope of this sample only. Previous browser evidence and independent findings remain separate.

| ID | Local checks | Outside this sample |
|---|---|---|
| SCN-A | Four trades through dispatch, interrupted work, approval, invoicing, reversal, repayment and reconciliation | Timed phone intake and location history |
| SCN-B | Repeat conversion, one service job, Field return and billing | Timed quote, signing and purchasing chain |
| SCN-C | Larger job, approval, package change, time, progress billing, punch list and reopening | End-to-end signed document comparison and warranty |
| SCN-D | Missing company details corrected by the authorized role, invited second company, branded PDF | Timed unaided setup and imports |
| SCN-E | Foreign people IDs denied, second-company branding, Field permissions | Simultaneous four-company access matrix and independent clearance |
| SCN-F | Flat and hourly pricing, missing costs, change terms, corrections and balance assertions | Full independent cent comparison across exports and accounting |
| SCN-G | Synthetic SQLite restore and overwrite protection | Hosted recovery and alert delivery |
| SCN-H | Electrical, plumbing, general construction and steel workflows with scripted corrections | Independent unaided week for each company |

The Flask request observer records route patterns, methods, response codes and test names. It excludes form values, URL parameters and credentials. A visit can be an expected denial or redirect. No visit count certifies a button, a visual result or a workflow. Zero visits in these two runs do not invalidate prior coverage.

The two runs passed 35 and 51 tests respectively. See tests1082.log and tests1083.log. The 1,139 requests exercised 62 POST patterns and 22 GET patterns from routes1079.csv. See crosswalk1084.csv for the actions and response codes. The previously recorded browser checks remain separate.

The local comparison gallery gallery1085.html pairs 16 original screenshots at 320 and 1366 pixels for payroll links, signing, labour suggestions and purchase failures. The accompanying gallery1085.json records exact revisions and image checksums.

Local Chromium login expiry on b910fde84bd4cbc244427d00edc6c92bd3babfbb at 320, 390, 820 and 1366 px. Shortened token lifetime with CSRF enabled. All 44 checks passed, including a fresh token, blank password, explicit sign-in and no replay. See after1086b.


## Invitation email on narrow phones

The longer synthetic company name pushed the proposal invitation 6 pixels beyond a 320 pixel screen. Its reference occupied three lines. The phone layout now hides the repeated badge and stacks labels above values. Compare before1089 and after1089. Both the original link and the company name remained intact. Chromium rendered the invitation without horizontal overflow at 320, 390, 820 and 1366 pixels. The 14 email identity tests passed in tests1089.log. Independent review remains open.

The signing alert uses plain text. The four sample widths show simulated text wrapping. Native email clients and actual delivery remain untested. Twenty register entries lack separate baseline captures, including supporting downloads. Their available results are identified individually.


## Change order review and company messages

The change order notice rendered for a synthetic second company contained misleading wording. The message assumed a named reviewer when none was supplied, promised a copy to a specific person and directed everyone to an iPhone. The corrected text and HTML use a named reviewer when available and a neutral greeting otherwise. The actual recipient rules, review links, approvals and sending logic are unchanged. The three new regression cases failed before the change and passed afterward.

Change order review and both internal proposal alerts also extended 52 pixels beyond a 320 pixel screen. The seven HTML templates now share phone layout rules. Compare before1091 and after1091. Ten messages at four widths kept the same links with no horizontal overflow. The additional after1092 run used local images, including simulated company logos. The earlier after1090 run covered the proposal total and expiry. The 52 targeted tests passed. No messages were delivered. Independent review remains open.


## Combined browser checks and pricing clarification

These synthetic journeys used separate disposable databases and enabled CSRF. See scenarios1100.json for exact build IDs and individual checks.

| Scenario | Evidence | Result and limits |
|---|---|---|
| B | combined1094 | At 390 px, opening New quote through one local capture took 1.157 seconds using a prepared customer and site. The stored total was $2,149.83. This measures automation after setup. |
| A, B, F | combined1095 | A separate seeded quote required consent. Two Office tabs converted it into one service call. A technician corrected time and added parts on a phone. Office approval, partial payment, overpayment refusal, reversal and repayment preserved $508.50 billed and $363.50 profit. No project was created. |
| E | combined1097 | Two administrators uploaded identical files. Each saw only their own result, downloaded the correct bytes and received a branded 404 for the other company's document. This covers two companies. |
| C, F | combined1096, after1098, after1099 | The estimate review identifies the $2,000 profit included in a synthetic $22,880 subcontract quote with $20,880 payable. The 8.74% uses selling price as the denominator. Both detail links opened the selected version. Repeating approval preserved one proposal at $25,854.40 including tax. |

The approval wording and pricing label changed after the first browser sample. The follow-up ran 35 checks on approval and 20 on estimate details. All 20 targeted regression tests passed. The 320 px element capture includes part of the sticky header. Use decision-320.jpg in after1098 for the top and approval-320.jpg in after1099 for the controls.

The second-company supplier cover in after1035 still needs a separate independent review. This affects six prior scoped entries for deck responses and construction drawings. The earlier checks remain valid only within their recorded scope.


## Evidence index and holdback

The local pins1103.csv index expands register references to 571 distinct Git revisions across 450 entries. Five revisions come from separate historical work. They document earlier checks and do not establish inclusion in the current build. The original register distinguishes corrections, verification runs and previous failures. The index includes all three.

At a62adc768af361d52c9ebe40fb0360fabdf6ae29, the 390 px Office flow in combined1101 passed 11 checks. A $588.24 holdback remained after the initial payment. Undo required a reason, and an older tab could not release the amount again after the correction. Releasing and paying the balance in two parts left a single settled invoice for $6,647.07. This used synthetic records and no payment provider.

## Service assignment recovery

A stale assignment or double booking produced a server error during a second-company handover test. Reproduced on a 390 px screen in before1106. The corrected screen in after1106 shows the warning and preserves the proposed person and time without changing the saved assignment. Two handover tests passed. Independent review remains open.
