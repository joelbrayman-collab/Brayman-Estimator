# Project page charts (20 Dec 2026)

- **Outstanding Actions** is a chart: Description, Task (the button), Responsible (Customer when the job is waiting on the customer, otherwise Office), Where it is at, Due. Source: `app/services/needs_attention.py` items, rendered in `app/templates/projects/detail.html`.
- **Project Documents** lists only completed documents, under headings (Estimates and Proposals, Contracts and Approvals, Change Orders, Supplier Quotes and Orders, Drawings and Specifications, Permits and Insurance, Invoices, Schedule, Photos, Closeout and Warranty, Other, Internal). Empty headings are hidden. Anything not finished (unsigned change orders, proposals awaiting an answer, contracts not yet signed, supplier quotes awaited) is in Outstanding Actions instead; a contract the system generated but nobody signed is not listed. Source: `app/services/project_documents_list.py`. Access and sensitivity rules are the Documents feature's own.
- Both charts stack each row into labelled lines when their box is narrower than 560px (container query in `design-system/projects.css`).
- Tests: `tests/test_project_home_charts.py`.
