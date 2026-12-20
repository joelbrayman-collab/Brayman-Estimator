# Project page charts (20 Dec 2026)

- **Outstanding Actions** is a chart: Description, Task (the button), Responsible (Customer when the job is waiting on the customer, otherwise Office), Where it is at, Due. Source: `app/services/needs_attention.py` items, rendered in `app/templates/projects/detail.html`.
- **Project Documents** is the complete list of everything filed on the job (uploads, estimates, plans, contracts, CaliSIGN signed copies), newest first, with View and Download. It reads the Documents feature's own search, so access and sensitivity rules are Documents'. Source: `app/services/project_documents_list.py`.
- Tests: `tests/test_project_home_charts.py`.
