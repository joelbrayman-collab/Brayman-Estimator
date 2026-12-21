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
    assert 'class="status status-tone-wait" data-attention-stage>Sent for e-signature<' in row, "a coloured pill"
    assert 'data-label="Task"' in row and ">Open<" in row


def test_project_documents_are_grouped_under_headings_and_hold_only_finished_documents(app):
    from tests.documents_support import STAFF, file_pdf, make_world, signed_in  # noqa: F401

    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    page = staff.get(f"/projects/{pid}").get_data(as_text=True)
    assert "data-project-document-list" in page
    assert "No documents on this job yet" in page and "completed documents" not in page.lower()
    file_pdf(world["owner"], "PROJECT", pid, "window-quote.pdf", "Window quote", type_code="SUPPLIER_QUOTE")
    file_pdf(world["owner"], "PROJECT", pid, "final-estimate.pdf", "Estimate", type_code="ESTIMATE")
    file_pdf(world["owner"], "PROJECT", pid, "signed-co.pdf", "Change order", type_code="CHANGE_ORDER")
    page = staff.get(f"/projects/{pid}").get_data(as_text=True)
    for heading in ("Estimates and Proposals", "Change Orders", "Supplier Quotes and Orders"):
        assert f'data-document-group="{heading}"' in page
    assert page.index("Estimates and Proposals") < page.index("Change Orders") < page.index("Supplier Quotes and Orders")
    assert 'data-document-group="Drawings and Specifications"' not in page, "empty groups are not shown"
    assert page.count("data-project-document>") == 3
    assert "/file?download=1" in page, "each document can be downloaded"
    assert "Signed and received documents" in page
    assert page.count('class="status status-sign-unsigned" data-document-status>Received<') == 3, "a PDF we were sent is Received, not Complete"
    assert "data-document-status>Complete<" not in page


def test_a_generated_but_unsigned_contract_is_not_listed_as_complete(app, monkeypatch):
    from types import SimpleNamespace as NS

    from app.services import project_documents_list as mod

    def doc(title, kind):
        return NS(title=title, document_type=kind, sensitivity="STANDARD", reference_number="", created_at=None,
                  created_by_name="", public_id="x" + title[:3])

    rows = [NS(document=doc("Draft contract", "CONTRACT"), source_kind="GENERATED_CONTRACT"),
            NS(document=doc("Signed contract SIGN-1", "SIGNED_CONTRACT"), source_kind="SIGNING_EXECUTED")]
    monkeypatch.setattr(mod, "connect_project_lazily", lambda *a, **k: None)
    monkeypatch.setattr(mod, "search", lambda *a, **k: NS(rows=rows))
    with app.test_request_context():
        groups = mod.project_documents_list(None, "org", 1)
    titles = [r["title"] for g in groups for r in g["rows"]]
    assert titles == ["Signed contract SIGN-1"]
    assert groups[0]["heading"] == "Contracts and Approvals"
