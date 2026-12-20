# Project page charts (20 Dec 2026)

- **Outstanding Actions** is a chart: Description, Task (the button), Responsible (Customer when the job is waiting on the customer, otherwise Office), Where it is at, Due. Source: `app/services/needs_attention.py` items, rendered in `app/templates/projects/detail.html`.
- **Completed Documents** lists every signed-and-finished document on the job (executed, or signed where no countersignature is needed), newest first, with a link to the record and a Download signed copy link. Source: `app/services/project_completed_documents.py`. Documents still out for signature do not appear. Only signed documents are listed; proposals and other files are not.
- Tests: `tests/test_project_home_charts.py`.
