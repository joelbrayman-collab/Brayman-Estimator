from tests.service_forms import co_rev as _co_rev
from datetime import date
from app.services.local_time import local_today
from decimal import Decimal
from io import BytesIO

import pytest
from pypdf import PdfReader

from app import create_app, db
from app.models import Client, Project
from app.project_controls import repository as repo
from app.project_controls.models import ChangeOrder
from app.project_controls.pdf import (
    generate_change_order_pdf,
    sanitize_change_order_filename,
)
from app.project_controls.services import (
    ChangeOrderServiceError,
    add_change_order_item,
    create_change_order,
    delete_change_order_item,
    update_change_order_item,
    update_change_order_status,
)
from app.services import create_estimate
from app.services.estimate_builder import (
    add_manual_line,
    create_section,
    update_version_pricing,
)


@pytest.fixture
def app():
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret-key",
        }
    )
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def project(app):
    client_row = Client(name="Acme Builders", company="Acme Inc")
    db.session.add(client_row)
    db.session.flush()
    project = Project(
        name="Bridge Rehab",
        address="100 River Rd",
        client_id=client_row.id,
        status="Active",
    )
    db.session.add(project)
    db.session.commit()
    return project


@pytest.fixture
def estimate(project):
    estimate = create_estimate(
        project_id=project.id,
        estimate_number="EST-2026-8001",
        title="Bridge Estimate",
    )
    version = estimate.current_version
    section = create_section(version, name="Structural")
    add_manual_line(
        section,
        line_type="Custom",
        description="Extra concrete",
        quantity=10,
        unit="cy",
        unit_cost=100,
        markup_percent=0,
    )
    update_version_pricing(
        version,
        overhead_percent=10,
        profit_percent=0,
        tax_percent=5,
    )
    return estimate


def _pdf_text(pdf_bytes):
    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def test_numbering_and_model_create(project):
    assert repo.next_change_order_number() == "CO-000001"
    co = create_change_order(
        project=project,
        title="Add pier protection",
        markup_percent=10,
        tax_percent=5,
    )
    assert co.number == "CO-000001"
    assert co.status == "Draft"
    assert repo.next_change_order_number() == "CO-000002"
    assert ChangeOrder.query.count() == 1


def test_repository_filters_and_search(project):
    create_change_order(project=project, title="Deck patch", status="Draft")
    create_change_order(
        project=project,
        title="Rail upgrade",
        status="Pending Approval",
        description="Guardrail extension",
    )
    results = repo.list_change_orders(status="Pending Approval")
    assert len(results) == 1
    assert results[0].title == "Rail upgrade"

    found = repo.list_change_orders(search="Bridge")
    assert len(found) == 2
    found = repo.list_change_orders(search="Guardrail")
    assert len(found) == 1


def test_item_calculations(project):
    co = create_change_order(
        project=project,
        title="Calc test",
        markup_percent=10,
        tax_percent=5,
    )
    add_change_order_item(
        co,
        description="Steel plate",
        quantity=2,
        unit="ea",
        unit_price="150.00",
    )
    co = db.session.get(ChangeOrder, co.id)
    assert co.subtotal == Decimal("300.00")
    assert co.markup == Decimal("30.00")
    assert co.tax == Decimal("16.50")
    assert co.total == Decimal("346.50")

    item = co.items[0]
    update_change_order_item(item, quantity=3)
    co = db.session.get(ChangeOrder, co.id)
    assert co.subtotal == Decimal("450.00")
    assert co.total == Decimal("519.75")

    delete_change_order_item(co.items[0])
    co = db.session.get(ChangeOrder, co.id)
    assert co.subtotal == Decimal("0.00")
    assert co.total == Decimal("0.00")


def test_status_approved_sets_date(project):
    co = create_change_order(project=project, title="Approve me")
    update_change_order_status(co, "Approved")
    assert co.status == "Approved"
    assert co.approved_date == local_today()


def test_create_from_estimate_copies_lines(estimate):
    version = estimate.current_version
    co = create_change_order(
        project=estimate.project,
        title="From estimate",
        estimate_version=version,
        copy_estimate_lines=True,
        markup_percent=0,
        tax_percent=0,
    )
    assert co.estimate_version_id == version.id
    assert len(co.items) == 1
    assert co.items[0].description == "Extra concrete"
    assert co.subtotal == Decimal("1000.00")


def test_list_detail_and_pdf_routes(client, project, estimate):
    co = create_change_order(
        project=project,
        title="Route CO",
        estimate_version=estimate.current_version,
    )
    add_change_order_item(
        co,
        description="Mobilization",
        quantity=1,
        unit="ls",
        unit_price="500",
    )

    listing = client.get("/project-controls/change-orders")
    assert listing.status_code == 200
    assert b"CO-000001" in listing.data
    assert b"Route CO" in listing.data

    detail = client.get(f"/project-controls/change-orders/{co.id}")
    assert detail.status_code == 200
    assert b"Overview" in detail.data
    assert b"Items" in detail.data

    items = client.get(f"/project-controls/change-orders/{co.id}?tab=items")
    assert b"Mobilization" in items.data

    pdf = client.get(f"/project-controls/change-orders/{co.id}/pdf")
    assert pdf.status_code == 200
    assert pdf.mimetype == "application/pdf"
    assert pdf.data.startswith(b"%PDF")
    assert sanitize_change_order_filename(co) in pdf.headers.get(
        "Content-Disposition", ""
    )

    text = _pdf_text(generate_change_order_pdf(co).getvalue())
    assert "Change Order" in text
    assert "Mobilization" in text
    assert "Brayman Construction Co. Inc." in text
    assert "Platform" not in text
    assert text.count("Brayman Construction Co. Inc.") >= 2


def test_create_from_estimate_version_route(client, estimate):
    version = estimate.current_version
    response = client.post(
        f"/estimates/{estimate.id}/versions/{version.id}/change-orders/new",
        data={
            "title": "Version CO",
            "description": "Scope add",
            "status": "Draft",
            "requested_date": local_today().isoformat(),
            "markup_percent": "0",
            "tax_percent": "0",
            "copy_estimate_lines": "on",
        },
        follow_redirects=True,
    )
    assert response.status_code == 200
    co = ChangeOrder.query.filter_by(title="Version CO").one()
    assert co.estimate_version_id == version.id
    assert len(co.items) == 1


def test_project_detail_shows_related_change_orders(client, project):
    create_change_order(project=project, title="Linked CO")
    response = client.get(f"/projects/{project.id}")
    assert response.status_code == 200
    assert b"Related Change Orders" in response.data
    assert b"Linked CO" in response.data
    assert b"Related Estimates" in response.data
    assert b"Related Proposals" in response.data


def test_dashboard_change_order_widgets(client, project):
    create_change_order(project=project, title="Open CO", status="Draft")
    pending = create_change_order(
        project=project,
        title="Pending CO",
        status="Pending Approval",
    )
    add_change_order_item(
        pending,
        description="Work",
        quantity=1,
        unit="ls",
        unit_price="100",
    )
    response = client.get("/")
    assert response.status_code == 200
    assert b"Open change orders" in response.data
    assert b"Change Order Value" not in response.data


def test_missing_change_order_pdf_404(client):
    response = client.get("/project-controls/change-orders/99999/pdf")
    assert response.status_code == 404


def test_invalid_item_rejected(project):
    co = create_change_order(project=project, title="Bad item")
    with pytest.raises(ChangeOrderServiceError):
        add_change_order_item(co, description="", quantity=1, unit="ea", unit_price=1)


def test_change_order_credit_lines_service_and_ui(client, project):
    co = create_change_order(
        project=project,
        title="Credit CO",
        markup_percent="0",
        tax_percent="13",
    )
    add_change_order_item(
        co,
        description="Base charge",
        quantity=1,
        unit="ls",
        unit_price="2000.00",
    )

    # Service allows negative unit_price on both add and update
    credit = add_change_order_item(
        co,
        description="Initial credit",
        quantity=1,
        unit="ea",
        unit_price="-100.00",
    )
    assert credit.unit_price == Decimal("-100.0000")
    assert credit.total == Decimal("-100.00")

    update_change_order_item(credit, unit_price="-150.00")
    assert credit.unit_price == Decimal("-150.0000")
    assert credit.total == Decimal("-150.00")

    # Add Line Item form allows negative unit_price (no min="0") and offers Credit option
    page = client.get(f"/project-controls/change-orders/{co.id}?tab=items")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert 'name="unit_price"' in html
    assert 'name="unit_price" value="0" step="0.0001" min="0"' not in html
    assert 'name="entry_type"' in html
    assert "Credit" in html

    # Adding a credit via entry_type="credit" with positive input stores negative unit_price
    resp = client.post(
        f"/project-controls/change-orders/{co.id}/items/new",
        data={**_co_rev(co.id),
            "description": "Brayman absorbs 50% of Home Depot receipt 7079-00002-95485 (credit)",
            "entry_type": "credit",
            "quantity": "1",
            "unit": "ea",
            "unit_price": "578.80",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"-$578.80" in resp.data

    # Adding a credit directly via negative unit_price also works
    resp = client.post(
        f"/project-controls/change-orders/{co.id}/items/new",
        data={**_co_rev(co.id),
            "description": "Brayman absorbs 50% of Rideau receipt 1218612 (credit)",
            "entry_type": "charge",
            "quantity": "1",
            "unit": "ea",
            "unit_price": "-386.49",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"-$386.49" in resp.data

    # Edit Item form pre-selects Credit, has no min="0" on unit_price, and saves negative updates
    edit_page = client.get(
        f"/project-controls/change-orders/{co.id}?tab=items&edit_item={credit.id}"
    )
    assert edit_page.status_code == 200
    edit_html = edit_page.get_data(as_text=True)
    assert 'option value="credit" selected' in edit_html
    assert f'name="unit_price" value="{credit.unit_price}" step="0.0001" min="0"' not in edit_html

    resp = client.post(
        f"/project-controls/change-orders/{co.id}/items/{credit.id}/edit",
        data={**_co_rev(co.id),
            "description": "Updated credit",
            "entry_type": "credit",
            "quantity": "1",
            "unit": "ea",
            "unit_price": "200.00",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Line item updated." in resp.data
    assert b"-$200.00" in resp.data

    # Verify change order subtotal reflects all credits: 2000 - 200 - 578.80 - 386.49 = 834.71
    db.session.refresh(co)
    assert co.subtotal == Decimal("834.71")


def test_estimate_change_order_receipt_preserves_choice_and_prevents_repeat_review(client, estimate, monkeypatch):
    import re
    from types import SimpleNamespace
    from app.services import change_order_review

    notices = []

    def capture(order, **kwargs):
        notices.append(order.id)
        return SimpleNamespace(sent=True, recipient_email="review@example.invalid")

    monkeypatch.setattr(change_order_review, "send_change_order_review_notice_result", capture)
    path = f"/estimates/{estimate.id}/versions/{estimate.current_version_id}/change-orders/new"

    def token():
        return re.search(r'name="submission_token" value="([^"]+)"', client.get(path).get_data(as_text=True))[1]

    data = dict(title="Wiring", project_id=estimate.project_id, status="Pending Approval",
                submission_token=token(), markup_percent="0", tax_percent="0", copy_estimate_lines="on")
    bad = client.post(path, data=dict(data, markup_percent="invalid"))
    assert b'name="copy_estimate_lines" checked' in bad.data and data["submission_token"].encode() in bad.data
    assert not ChangeOrder.query.count()
    first = client.post(path, data=data)
    again = client.post(path, data=data)
    assert first.status_code == again.status_code == 302 and first.location == again.location
    order = ChangeOrder.query.one()
    assert notices == [order.id] and len(order.items) == 1
    changed = client.post(path, data=dict(data, copy_estimate_lines=""))
    assert b"This form was already used" in changed.data and ChangeOrder.query.count() == 1
    assert client.post(path, data=dict(data, submission_token=token())).status_code == 302
    assert ChangeOrder.query.count() == 2 and len(notices) == 2


def test_estimate_order_refuses_wrong_project_and_invalid_date(client, estimate):
    path = f"/estimates/{estimate.id}/versions/{estimate.current_version_id}/change-orders/new"
    for fields in (dict(project_id=999999), dict(requested_date="not a date")):
        error = client.post(path, data=dict(title="Scope", **fields))
        assert b"Create Change Order" in error.data and b"does not match format" not in error.data
        assert not ChangeOrder.query.count()


@pytest.mark.parametrize("start,end", [("invalid", "2026-01-01"), ("2026-02-01", "2026-01-01"), ("", "2026-02-30")])
def test_invalid_change_order_filters_offer_recovery(client, project, start, end):
    response = client.get("/project-controls/change-orders", query_string={
        "project_id": project.id, "q": "Panel", "date_from": start, "date_to": end,
    })
    assert response.status_code == 200
    assert b'data-date-error' in response.data and b'value="Panel"' in response.data
    assert b"No change orders found" not in response.data


def test_invalid_credit_preserved_only_on_current_revision(client, project):
    co = create_change_order(project=project, title="Fixture swap")
    path = f"/project-controls/change-orders/{co.id}/items/new"
    draft = dict(_co_rev(co.id), description="Unused fixtures", entry_type="credit",
                 quantity="3", unit="ea", unit_price="oops")
    error = client.post(path, data=draft)
    assert error.status_code == 200
    assert b'value="Unused fixtures"' in error.data and b'value="credit" selected' in error.data
    assert b'value="oops"' in error.data and not co.items
    add_change_order_item(co, description="New work", quantity=1, unit="ea", unit_price=25)
    stale = client.post(path, data=draft, follow_redirects=True)
    assert b'New work' in stale.data and b'Unused fixtures' not in stale.data
    assert len(co.items) == 1


@pytest.mark.parametrize("bad_date", ["2026-02-30", "not-a-date"])
def test_change_order_date_recovery(client, project, bad_date):
    co = create_change_order(project=project, title="Original")
    for path in ("new", f"{co.id}/edit"):
        response = client.post(f"/project-controls/change-orders/{path}", data={
            **_co_rev(co.id), "project_id": project.id, "title": "Correction",
            "requested_date": bad_date, "notes": "Keep my notes",
        })
        assert b"Choose a valid requested date." in response.data
        assert b"Keep my notes" in response.data and b"does not match format" not in response.data
        assert ChangeOrder.query.one().title == "Original"
