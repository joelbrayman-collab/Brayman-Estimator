"""Project page: Outstanding Actions as a chart and a Completed Documents chart (Joel, 20 Dec 2026).
Synthetic data only."""

from __future__ import annotations


from tests.test_calisign_esignature_client import (  # noqa: F401  (fixtures)
    _html, _sent_co, app, client,
)


def _project_page(client, change_order):
    return _html(client.get(f"/projects/{change_order.project_id}"))


def test_outstanding_actions_is_a_chart_with_five_columns(app, client):
    change_order, request, _path = _sent_co(app, client)
    page = _project_page(client, change_order)
    head = page[page.index('class="na-head"'):]
    head = head[: head.index("</div>")]
    for column in ("Description", "Task", "Responsible", "Where it is at", "Due"):
        assert column in head
    row = page[page.index("waiting for signature"):]
    row = row[: row.index("</li>")]
    assert 'data-label="Responsible">Customer<' in row, "waiting on the customer, not the office"
    assert "Sent for e-signature" in row
    assert 'data-label="Task"' in row and ">Open<" in row


def test_project_documents_lists_every_filed_document(app):
    from tests.documents_support import STAFF, ctx, file_pdf, make_world, signed_in, text_pdf  # noqa: F401

    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    page = staff.get(f"/projects/{pid}").get_data(as_text=True)
    assert "data-project-document-list" in page
    assert "No documents are filed on this job yet." in page or "data-project-document" in page
    file_pdf(world["owner"], "PROJECT", pid, "site-plan.pdf", "Site plan for the job")
    file_pdf(world["owner"], "PROJECT", pid, "window-quote.pdf", "Window quote")
    page = staff.get(f"/projects/{pid}").get_data(as_text=True)
    head = page[page.index('class="docs-head"'):]
    head = head[: head.index("</div>")]
    for column in ("Document", "Kind", "Source", "Added", "Open"):
        assert column in head
    assert page.count("data-project-document>") == 2
    assert "site-plan" in page and "window-quote" in page
    assert "/file?download=1" in page, "each document can be downloaded"
