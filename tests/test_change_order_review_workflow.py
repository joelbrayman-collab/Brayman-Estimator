"""Tests for Ben's mobile Change Order review-and-send workflow and CaliSIGN CC (16 Dec 2026)."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
import pytest

from app import create_app, db
from app.models.client import Client
from app.models.project import Project
from app.models.signing import SigningRequest
from app.models.transactional_message import (
    TEMPLATE_CO_REVIEW_NOTICE,
    TEMPLATE_SIGNING_INVITATION,
    TransactionalMessage,
)
from app.project_controls.services import add_change_order_item, create_change_order
from app.services.change_order_review import build_review_token


@pytest.fixture
def app():
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret-key",
            "WTF_CSRF_ENABLED": False,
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


def _pdf_text(pdf_bytes: bytes) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(pdf_bytes)).pages)


def _make_client_and_project(organization_id="ORG-001"):
    client = Client(
        name="Bart Geleynse",
        email="bart@example.com",
        organization_id=organization_id,
    )
    db.session.add(client)
    db.session.flush()
    project = Project(
        name="Geleynse Kitchen Reno",
        client_id=client.id,
        organization_id=organization_id,
    )
    db.session.add(project)
    db.session.commit()
    return client, project


def test_co_generation_emails_ben_and_mobile_review_approves_and_sends_with_cc(
    app, client, tmp_path
):
    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path)
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@brayman.ca, ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_NAME"] = "Ben"

    customer, project = _make_client_and_project()

    # 1. Joel creates a Change Order -> review email goes straight to Ben
    resp = client.post(
        "/project-controls/change-orders/new",
        data={
            "project_id": str(project.id),
            "title": "Extra Pantry Shelving",
            "description": "Add custom oak pantry shelving per phone call.",
            "reason": "Client requested addition.",
            "status": "Draft",
            "markup_percent": "0",
            "tax_percent": "13",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Email Review Link to Ben" in resp.data

    review_msg = (
        TransactionalMessage.query.filter_by(template_id=TEMPLATE_CO_REVIEW_NOTICE)
        .order_by(TransactionalMessage.id.desc())
        .first()
    )
    assert review_msg is not None
    assert review_msg.to_email == "ben@brayman.ca"

    captures = sorted(Path(tmp_path).glob("*-CO_REVIEW_NOTICE.txt"))
    assert len(captures) == 1
    notice_text = captures[0].read_text()
    assert "No password is needed." in notice_text
    assert "Confirm this is ready to send to Bart Geleynse" in notice_text
    assert "/co-review/" in notice_text

    # Extract the exact CO id & build/use review link from an unauthenticated (iPhone) client
    co_id = int(review_msg.related_id)
    from app.project_controls.repository import get_change_order

    co = get_change_order(co_id, organization_id="ORG-001")
    add_change_order_item(
        co,
        description="Custom oak shelving installed",
        quantity=1,
        unit="ls",
        unit_price="850.00",
    )

    token = build_review_token(
        co,
        reviewer_email="ben@brayman.ca",
        reviewer_name="Ben",
    )

    # 2. Signed-out iPhone client opens /co-review/<token> with NO password needed
    iphone = app.test_client()
    page = iphone.get(f"/co-review/{token}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Extra Pantry Shelving" in html
    assert "Bart Geleynse" in html
    assert "Confirm this is ready to send to Bart Geleynse" in html
    assert "Approve &amp; Send to Customer" in html
    assert "joel@brayman.ca" in html
    assert "ben@brayman.ca" in html

    # 3. iPhone PDF link serves the PR #37 Change Order PDF unchanged
    pdf_resp = iphone.get(f"/co-review/{token}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    pdf_text = _pdf_text(pdf_resp.data)
    assert "Change Order" in pdf_text
    assert "Brayman Construction Co. Inc." in pdf_text
    assert "Platform" not in pdf_text

    # 4. Submitting without ticking "Confirm this is ready to send to Bart Geleynse" is blocked
    blocked = iphone.post(
        f"/co-review/{token}/send",
        data={
            "signer_name": customer.name,
            "signer_email": customer.email,
        },
    )
    assert blocked.status_code == 400
    assert b"Confirm this is ready to send to Bart Geleynse" in blocked.data
    assert SigningRequest.query.count() == 0

    # 5. Ticking the confirmation warning approves the CO and triggers CaliSIGN with Ben & Joel CC'd
    sent = iphone.post(
        f"/co-review/{token}/send",
        data={
            "signer_name": customer.name,
            "signer_email": customer.email,
            "confirm_ready": "yes",
            "countersign_required": "yes",
            "expiry_days": "7",
        },
    )
    assert sent.status_code == 200
    assert b"Sent to Bart Geleynse!" in sent.data

    db.session.refresh(co)
    assert co.status == "Approved"

    signing_req = SigningRequest.query.filter_by(source_record_id=co.id).first()
    assert signing_req is not None
    assert signing_req.status == "SENT"

    invite_msg = (
        TransactionalMessage.query.filter_by(template_id=TEMPLATE_SIGNING_INVITATION)
        .order_by(TransactionalMessage.id.desc())
        .first()
    )
    assert invite_msg is not None
    assert invite_msg.to_email == "bart@example.com"

    invite_captures = sorted(Path(tmp_path).glob("*-SIGNING_INVITATION.txt"))
    assert len(invite_captures) == 1
    invite_text = invite_captures[0].read_text()
    assert "Cc: joel@brayman.ca, ben@brayman.ca" in invite_text

    # 6. Re-opening /co-review/<token> shows already-sent status and hides Send form
    reopen = iphone.get(f"/co-review/{token}")
    assert reopen.status_code == 200
    assert b"Already sent via CaliSIGN" in reopen.data
    assert b"data-co-mobile-send-form" not in reopen.data


def test_manual_send_review_notice_and_invalid_token_404(app, client, tmp_path):
    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path)
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@brayman.ca, ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"

    _customer, project = _make_client_and_project()
    co = create_change_order(
        project=project,
        title="Manual Notice CO",
        status="Draft",
        markup_percent="0",
        tax_percent="13",
    )

    resp = client.post(
        f"/project-controls/change-orders/{co.id}/send-review-notice",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Review &amp; send link emailed to ben@brayman.ca." in resp.data

    iphone = app.test_client()
    assert iphone.get("/co-review/not-a-valid-token").status_code == 404
