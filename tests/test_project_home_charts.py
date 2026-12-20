"""Project page: Outstanding Actions as a chart and a Completed Documents chart (Joel, 20 Dec 2026).
Synthetic data only."""

from __future__ import annotations

from datetime import datetime

from app import db
from app.models.signing import STATUS_EXECUTED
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


def test_completed_documents_lists_only_finished_documents(app, client):
    change_order, request, _path = _sent_co(app, client)
    page = _project_page(client, change_order)
    assert "data-completed-documents" in page
    assert "No documents have been signed and completed" in page, "a document still out for signature is not complete"
    assert "data-completed-document>" not in page
    request.status = STATUS_EXECUTED
    request.executed_at = datetime(2026, 12, 20, 15, 0)
    db.session.commit()
    page = _project_page(client, change_order)
    assert "data-completed-document>" in page
    assert request.request_number in page
    assert f"/signing-requests/{request.id}/executed" in page, "the signed copy can be downloaded"
    assert "Dec 20, 2026" in page
