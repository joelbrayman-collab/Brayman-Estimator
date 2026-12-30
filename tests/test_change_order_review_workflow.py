"""End-to-end tests for Ben's iPhone Change Order review-and-send workflow (16 Dec 2026)."""

from __future__ import annotations

from tests.service_forms import co_rev as _co_rev
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
import pytest

from app import create_app, db
from app.models.client import Client
from app.models.organization import Organization
from app.models.project import Project
from app.models.signing import SigningRequest
from app.models.transactional_message import (
    TEMPLATE_CO_REVIEW_NOTICE,
    TEMPLATE_SIGNING_INVITATION,
    TransactionalMessage,
)
from app.project_controls.services import (
    add_change_order_item,
    create_change_order,
    update_change_order_status,
)
from app.services.change_order_review import (
    ChangeOrderReviewError,
    approve_and_send_change_order_via_review_link,
    build_review_token,
    change_order_review_fingerprint,
    send_change_order_review_notice_result,
)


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


def _make_client_and_project(organization_id: str = "ORG-001"):
    customer = Client(
        name="Bart Geleynse",
        email="bart@example.com",
        organization_id=organization_id,
    )
    db.session.add(customer)
    db.session.flush()
    project = Project(
        name="Geleynse Kitchen Reno",
        client_id=customer.id,
        organization_id=organization_id,
    )
    db.session.add(project)
    db.session.commit()
    return customer, project


def test_draft_creation_does_not_email_ben_until_pending_approval_and_mobile_send_with_cc(
    app, client, tmp_path
):
    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path)
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@brayman.ca, ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_NAME"] = "Ben"

    customer, project = _make_client_and_project()

    # 1. Joel creates a Draft Change Order — Ben must NOT be emailed at $0 before line items exist
    resp = client.post(
        "/project-controls/change-orders/new",
        data={
            "project_id": str(project.id),
            "title": "Add pantry pocket door",
            "description": "Supply and install solid-core pocket door in pantry.",
            "reason": "Client requested on site call with Ben.",
            "status": "Draft",
            "tax_percent": "13.00",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert (
        TransactionalMessage.query.filter_by(template_id=TEMPLATE_CO_REVIEW_NOTICE).count()
        == 0
    )

    from app.project_controls.models import ChangeOrder

    co = ChangeOrder.query.order_by(ChangeOrder.id.desc()).first()
    assert co is not None
    add_change_order_item(
        co,
        description="Pocket door frame, slab, and trim",
        quantity=1,
        unit="ls",
        unit_price=1250,
    )

    # 2. Moving status to Pending Approval emails Ben with the real total ($1,412.50)
    status_resp = client.post(
        f"/project-controls/change-orders/{co.id}/status",
        data={**_co_rev(co.id), "status": "Pending Approval"},
        follow_redirects=True,
    )
    assert status_resp.status_code == 200
    assert b"Review link emailed to ben@brayman.ca" in status_resp.data

    notice = TransactionalMessage.query.filter_by(
        template_id=TEMPLATE_CO_REVIEW_NOTICE
    ).first()
    assert notice is not None
    assert notice.to_email == "ben@brayman.ca"
    assert notice.status in {"ACCEPTED", "LOCAL_CAPTURED"}

    captured_files = sorted(Path(tmp_path).glob("*.txt"))
    assert captured_files, "Expected captured plain-text email for CO_REVIEW_NOTICE"
    notice_text = captured_files[-1].read_text(encoding="utf-8")
    assert "No password is needed" in notice_text
    assert 'Confirm this is ready to send to Bart Geleynse' in notice_text
    assert "$1,412.50" in notice_text
    assert "/co-review/" in notice_text

    # Extract the exact /co-review/<token> path from the emailed text
    review_path = ""
    for line in notice_text.splitlines():
        if "/co-review/" in line:
            review_path = line.split("/co-review/", 1)[1].strip()
            review_path = "/co-review/" + review_path.split()[0]
            break
    assert review_path.startswith("/co-review/")

    # 3. Signed-out iPhone client opens the review link (NO password required)
    mobile_client = app.test_client()
    page = mobile_client.get(review_path)
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Add pantry pocket door" in html
    assert "Bart Geleynse" in html
    assert "bart@example.com" in html
    assert "readonly" in html
    assert "Confirm this is ready to send to Bart Geleynse" in html
    assert "joel@brayman.ca" in html and "ben@brayman.ca" in html

    # 4. PR #37 Change Order PDF is served unchanged from the review link
    pdf_resp = mobile_client.get(f"{review_path}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    pdf_txt = _pdf_text(pdf_resp.data)
    assert "Change Order" in pdf_txt
    assert "Brayman Construction Co. Inc." in pdf_txt
    assert "Platform" not in pdf_txt

    fp = change_order_review_fingerprint(
        co,
        on_file_signer_name=customer.name,
        on_file_signer_email=customer.email,
    )

    # 5. Missing confirmation checkbox blocks send
    blocked = mobile_client.post(
        f"{review_path}/send",
        data={
            "signer_name": customer.name,
            "signer_email": customer.email,
            "review_fingerprint": fp,
        },
    )
    assert blocked.status_code == 400
    assert "Confirm this is ready to send to Bart Geleynse" in blocked.get_data(as_text=True)

    # 6. Stale fingerprint (CO edited after Ben opened it) blocks send
    stale = mobile_client.post(
        f"{review_path}/send",
        data={
            "signer_name": customer.name,
            "signer_email": customer.email,
            "confirm_ready": "yes",
            "review_fingerprint": "stale-fingerprint",
        },
    )
    assert stale.status_code == 400
    assert "updated after you opened it" in stale.get_data(as_text=True)

    # 7. Confirmed send approves CO, ignores tampered email/countersign, and sends via CaliSIGN with CC
    sent_resp = mobile_client.post(
        f"{review_path}/send",
        data={
            "signer_name": "Attacker Override",
            "signer_email": "attacker@evil.example",
            "countersign_required": "no",
            "confirm_ready": "yes",
            "review_fingerprint": fp,
        },
    )
    assert sent_resp.status_code == 200
    sent_html = sent_resp.get_data(as_text=True)
    assert 'data-co-review-sent="true"' in sent_html
    assert "bart@example.com" in sent_html
    assert "attacker@evil.example" not in sent_html

    db.session.refresh(co)
    assert co.status == "Approved"

    signing_req = SigningRequest.query.order_by(SigningRequest.id.desc()).first()
    assert signing_req is not None
    assert signing_req.status == "SENT"
    assert signing_req.countersign_required is True

    invite_msg = TransactionalMessage.query.filter_by(
        template_id=TEMPLATE_SIGNING_INVITATION
    ).first()
    assert invite_msg is not None
    assert invite_msg.to_email == "bart@example.com"
    assert invite_msg.status in {"ACCEPTED", "LOCAL_CAPTURED"}

    # Verify captured CaliSIGN email contains Cc: joel@brayman.ca, ben@brayman.ca
    invite_captures = [
        p.read_text(encoding="utf-8")
        for p in sorted(Path(tmp_path).glob("*.txt"))
        if "To: bart@example.com" in p.read_text(encoding="utf-8")
    ]
    assert invite_captures, "Expected captured CaliSIGN email to bart@example.com"
    assert "Cc:" in invite_captures[-1]
    assert "joel@brayman.ca" in invite_captures[-1]
    assert "ben@brayman.ca" in invite_captures[-1]

    # 8. Re-opening the review link shows Already Sent and hides the Send form
    reopen = mobile_client.get(review_path)
    assert reopen.status_code == 200
    reopen_html = reopen.get_data(as_text=True)
    assert 'data-co-review-already-sent="true"' in reopen_html
    assert 'data-co-mobile-send-form="true"' not in reopen_html


def test_manual_send_review_notice_warning_closed_status_and_security_guards(app, client, tmp_path):
    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path)
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@brayman.ca, ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"

    _customer, project = _make_client_and_project()
    co = create_change_order(
        project=project,
        title="Extra exterior hose bib",
        description="Install frost-free hose bib on north wall.",
        tax_percent=13,
    )
    add_change_order_item(
        co,
        description="Frost-free hose bib + plumbing",
        quantity=1,
        unit="ea",
        unit_price=450,
    )

    # Office detail page shows the manual button; once Approved, CaliSIGN form shows confirmation checkbox
    detail = client.get(f"/project-controls/change-orders/{co.id}")
    assert detail.status_code == 200
    assert "Email Review Link to Ben" in detail.get_data(as_text=True)

    update_change_order_status(co, "Approved")
    approved_detail = client.get(f"/project-controls/change-orders/{co.id}")
    assert approved_detail.status_code == 200
    assert "Confirm this is ready to send to Bart Geleynse" in approved_detail.get_data(as_text=True)

    # Manual resend route emails Ben
    resend = client.post(
        f"/project-controls/change-orders/{co.id}/send-review-notice",
        follow_redirects=True,
    )
    assert resend.status_code == 200
    assert b"Review &amp; send link emailed to ben@brayman.ca" in resend.data

    # Cross-org isolation: another org must NOT disclose COs to ORG-001's reviewer
    other_org = Organization(id="ORG-OTHER", legal_name="Other Builder", display_name="Other Builder")
    db.session.add(other_org)
    db.session.commit()
    _other_cust, other_proj = _make_client_and_project(organization_id="ORG-OTHER")
    other_co = create_change_order(
        project=other_proj,
        title="Secret Other Org CO",
        tax_percent=13,
        organization_id="ORG-OTHER",
    )
    other_notice = send_change_order_review_notice_result(other_co)
    assert other_notice.sent is False
    assert other_notice.recipient_email is None

    # Closed status (Cancelled) cannot be approved/sent from a mobile review link
    update_change_order_status(co, "Cancelled")
    token = build_review_token(co, reviewer_email="ben@brayman.ca", reviewer_name="Ben")
    mobile_client = app.test_client()
    closed_page = mobile_client.get(f"/co-review/{token}")
    assert closed_page.status_code == 200
    assert 'data-co-mobile-send-form="true"' not in closed_page.get_data(as_text=True)

    with pytest.raises(ChangeOrderReviewError, match="Cancelled"):
        approve_and_send_change_order_via_review_link(
            co.id,
            organization_id=co.organization_id,
            reviewer_name="Ben",
            reviewer_email="ben@brayman.ca",
            creator_user_id=None,
            signer_name="Bart Geleynse",
            signer_email="bart@example.com",
            confirmed_ready=True,
        )

    # Invalid token returns 404
    assert mobile_client.get("/co-review/not-a-valid-token").status_code == 404


def test_mobile_inline_editing_audit_history_and_lock_after_send(app, client, tmp_path):
    from app.models.user import User

    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path)
    app.config["OUTGOING_DOCUMENT_CC"] = "ben@brayman.ca,joel@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_NAME"] = "Ben"

    user = User.query.first()
    if user is None:
        user = User(
            email="joel@brayman.ca",
            name="Joel",
            organization_id="ORG-001",
            role="admin",
            is_active=True,
        )
        user.set_password("test-password")
        db.session.add(user)
        db.session.commit()

    _cust, project = _make_client_and_project()
    co = create_change_order(
        project=project,
        title="Original CO Title",
        description="Original scope",
        reason="Client call",
        notes="Original note",
        tax_percent=13,
    )
    other_co = create_change_order(
        project=project,
        title="Separate CO",
        tax_percent=13,
    )
    other_item = add_change_order_item(
        other_co,
        description="Other CO line",
        quantity=1,
        unit="ea",
        unit_price=100,
    )

    token = build_review_token(
        co,
        reviewer_email="ben@brayman.ca",
        reviewer_name="Ben",
        creator_user_id=user.id,
    )
    mobile = app.test_client()

    refused = mobile.post(
        f"/co-review/{token}/details",
        data={"title": "  ", "description": "New scope", "reason": "Site visit", "notes": "Keep <draft>"},
    )
    assert refused.status_code == 400
    assert b"Keep &lt;draft&gt;" in refused.data and b"Your edits have not been saved" in refused.data
    db.session.refresh(co)
    assert co.title == "Original CO Title" and co.notes == "Original note"

    # 1. Edit details on Draft CO via mobile review link
    resp = mobile.post(
        f"/co-review/{token}/details",
        data={
            "title": "Updated Field Title",
            "description": "Updated scope from site",
            "reason": "Updated reason",
            "notes": "Confirmed on site with Bart",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert "Change Order details saved." in resp.get_data(as_text=True)
    db.session.refresh(co)
    assert co.title == "Updated Field Title"
    assert co.description == "Updated scope from site"
    assert co.reason == "Updated reason"
    assert co.notes == "Confirmed on site with Bart"

    # 2. Add charge item and credit item via mobile review link
    add_charge = mobile.post(
        f"/co-review/{token}/items/add",
        data={
            "description": "Extra oak stair nosing",
            "entry_type": "charge",
            "quantity": "2",
            "unit": "ea",
            "unit_price": "250.00",
        },
        follow_redirects=True,
    )
    assert add_charge.status_code == 200
    add_credit = mobile.post(
        f"/co-review/{token}/items/add",
        data={
            "description": "Brayman 50% material credit",
            "entry_type": "credit",
            "quantity": "1",
            "unit": "ea",
            "unit_price": "100.00",
        },
        follow_redirects=True,
    )
    assert add_credit.status_code == 200
    db.session.refresh(co)
    assert len(co.items) == 2
    assert float(co.subtotal) == pytest.approx(400.00)
    assert float(co.tax) == pytest.approx(52.00)
    assert float(co.total) == pytest.approx(452.00)

    for path in ("add", f"{co.items[0].id}/edit"):
        invalid = mobile.post(
            f"/co-review/{token}/items/{path}",
            data={"description": " ", "quantity": "3", "unit": "box", "unit_price": "12.75", "entry_type": "credit"},
        )
        assert invalid.status_code == 400
        assert invalid.data.count(b'id="correct-line"') == 1
        assert invalid.data.count(b'value="12.75"') == 1
        db.session.refresh(co)
        assert len(co.items) == 2 and float(co.total) == pytest.approx(452.00)

    # 3. Edit first item and delete second item
    first_id = co.items[0].id
    second_id = co.items[1].id
    edit_resp = mobile.post(
        f"/co-review/{token}/items/{first_id}/edit",
        data={
            "description": "Extra oak stair nosing (installed)",
            "entry_type": "charge",
            "quantity": "3",
            "unit": "ea",
            "unit_price": "200.00",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    del_resp = mobile.post(
        f"/co-review/{token}/items/{second_id}/delete",
        follow_redirects=True,
    )
    assert del_resp.status_code == 200
    db.session.refresh(co)
    assert len(co.items) == 1
    assert float(co.subtotal) == pytest.approx(600.00)
    assert float(co.total) == pytest.approx(678.00)

    # 4. Cross-CO item edit/delete must be rejected
    bad_edit = mobile.post(
        f"/co-review/{token}/items/{other_item.id}/edit",
        data={"description": "Hijack", "entry_type": "charge", "quantity": "1", "unit": "ea", "unit_price": "1"},
    )
    assert bad_edit.status_code == 400
    bad_del = mobile.post(f"/co-review/{token}/items/{other_item.id}/delete")
    assert bad_del.status_code == 400

    # 5. Office History tab shows Ben (via review link) with before/after values
    hist_resp = client.get(f"/project-controls/change-orders/{co.id}?tab=history")
    assert hist_resp.status_code == 200
    hist_html = hist_resp.get_data(as_text=True)
    assert "Ben (via review link)" in hist_html
    assert "Original CO Title" in hist_html
    assert "Updated Field Title" in hist_html
    assert "Extra oak stair nosing (installed)" in hist_html

    # 6. Send via mobile review link -> locks editing and matches frozen CaliSIGN PDF
    fp = change_order_review_fingerprint(
        co,
        on_file_signer_name="Bart Geleynse",
        on_file_signer_email="bart@example.com",
    )
    send_resp = mobile.post(
        f"/co-review/{token}/send",
        data={
            "signer_name": "Bart Geleynse",
            "signer_email": "bart@example.com",
            "confirm_ready": "yes",
            "review_fingerprint": fp,
            "expiry_days": "7",
        },
    )
    assert send_resp.status_code == 200
    assert 'data-co-review-sent="true"' in send_resp.get_data(as_text=True)

    # All edit routes are now locked (400)
    assert mobile.post(
        f"/co-review/{token}/details",
        data={"title": "After Send", "description": "", "reason": "", "notes": ""},
    ).status_code == 400
    assert mobile.post(
        f"/co-review/{token}/items/add",
        data={"description": "Late item", "entry_type": "charge", "quantity": "1", "unit": "ea", "unit_price": "10"},
    ).status_code == 400

    # Sent CO PDF matches the frozen CaliSIGN artifact byte-for-byte
    req = SigningRequest.query.order_by(SigningRequest.id.desc()).first()
    assert req is not None and req.frozen_artifact is not None
    from app.services.signing import retrieve_frozen_artifact_bytes

    frozen_bytes = retrieve_frozen_artifact_bytes(req.frozen_artifact)
    mobile_pdf = mobile.get(f"/co-review/{token}/pdf")
    office_pdf = client.get(f"/project-controls/change-orders/{co.id}/pdf")
    assert mobile_pdf.data == frozen_bytes
    assert office_pdf.data == frozen_bytes
    assert mobile_pdf.cache_control.no_store and office_pdf.cache_control.no_store

    # Simulate a missing signed copy with a valid original still on file.
    req.status = "EXECUTED"
    db.session.commit()
    unavailable = client.get(f"/project-controls/change-orders/{co.id}/pdf")
    assert unavailable.status_code == 503 and unavailable.cache_control.no_store
    assert b"Back to the change order" in unavailable.data
    assert mobile.get(f"/co-review/{token}/pdf").data == frozen_bytes

    # A corrupted original must not be regenerated for the bearer of a review link.
    req.frozen_artifact.sha256 = "0" * 64
    db.session.commit()
    damaged = mobile.get(f"/co-review/{token}/pdf")
    assert damaged.status_code == 503 and damaged.cache_control.no_store
    assert b"Back to the change order" in damaged.data and b"SHA" not in damaged.data


def test_include_receipts_and_invoices_toggle_warning_and_pdf_calisign_package(app, client, tmp_path):
    from io import BytesIO
    from pypdf import PdfReader
    from reportlab.pdfgen import canvas as rl_canvas
    from app.models.documents import (
        CONTEXT_PROJECT,
        ORIGIN_UPLOAD,
        SOURCE_UPLOAD,
        STATUS_ACTIVE,
        Document,
        DocumentLink,
        DocumentVersion,
    )
    from app.models.user import User
    from app.services import document_storage
    from app.services.change_order_meta import get_include_receipts_and_invoices
    from app.services.signing import retrieve_frozen_artifact_bytes

    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path / "mail")
    app.config["DOCUMENT_ROOT"] = str(tmp_path / "docs")
    app.config["OUTGOING_DOCUMENT_CC"] = "ben@brayman.ca,joel@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_NAME"] = "Ben"

    user = User.query.first()
    if user is None:
        user = User(
            email="joel@brayman.ca",
            name="Joel",
            organization_id="ORG-001",
            role="admin",
            is_active=True,
        )
        user.set_password("test-password")
        db.session.add(user)
        db.session.commit()

    _cust, project = _make_client_and_project()
    co = create_change_order(
        project=project,
        title="Allen Jacques Materials CO",
        tax_percent=13,
    )
    add_change_order_item(co, description="Home Depot materials", quantity=1, unit="ls", unit_price=500)

    # Create a real supplier invoice PDF linked to the project
    inv_buf = BytesIO()
    c = rl_canvas.Canvas(inv_buf)
    c.drawString(72, 720, "Home Depot Supplier Invoice #7079-00002-95485")
    c.showPage()
    c.save()
    inv_bytes = inv_buf.getvalue()
    key, sha = document_storage.store_bytes(co.organization_id, inv_bytes, ".pdf")
    doc = Document(
        organization_id=co.organization_id,
        title="Home Depot Receipt 7079-00002-95485",
        document_type="INVOICE",
        status=STATUS_ACTIVE,
        origin=ORIGIN_UPLOAD,
        counterparty="Home Depot",
        created_by_user_id=user.id,
        created_by_name="Joel",
    )
    db.session.add(doc)
    db.session.flush()
    db.session.add(
        DocumentVersion(
            organization_id=co.organization_id,
            document_id=doc.id,
            version_number=1,
            is_current=True,
            source_kind=SOURCE_UPLOAD,
            storage_key=key,
            sha256=sha,
            byte_size=len(inv_bytes),
            media_type="application/pdf",
            original_filename="home-depot-invoice.pdf",
            created_by_user_id=user.id,
            created_by_name="Joel",
        )
    )
    db.session.add(
        DocumentLink(
            organization_id=co.organization_id,
            document_id=doc.id,
            context_kind=CONTEXT_PROJECT,
            project_id=project.id,
            linked_by_user_id=user.id,
            linked_by_name="Joel",
        )
    )
    db.session.commit()

    # Off by default -> CO PDF has only 1 page (no supplier invoice attached)
    assert get_include_receipts_and_invoices(co) is False
    base_pdf = client.get(f"/project-controls/change-orders/{co.id}/pdf")
    assert base_pdf.status_code == 200
    assert len(PdfReader(BytesIO(base_pdf.data)).pages) == 1

    # Both office CO page and mobile review page show the confirmation warning wording
    office_html = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert "You are about to attach supplier invoices" in office_html
    assert "1 supplier invoice/receipt on this project" in office_html

    token = build_review_token(co, reviewer_email="ben@brayman.ca", reviewer_name="Ben", creator_user_id=user.id)
    mobile = app.test_client()
    mobile_html = mobile.get(f"/co-review/{token}").get_data(as_text=True)
    assert "You are about to attach supplier invoices" in mobile_html

    # Toggle ON from mobile review page -> CO PDF AND CaliSIGN frozen package carry the supplier invoice page
    toggle_resp = mobile.post(
        f"/co-review/{token}/receipts",
        data={"include_receipts_and_invoices": "yes"},
        follow_redirects=True,
    )
    assert toggle_resp.status_code == 200
    assert get_include_receipts_and_invoices(co) is True

    with_inv_pdf = mobile.get(f"/co-review/{token}/pdf")
    assert with_inv_pdf.status_code == 200
    assert len(PdfReader(BytesIO(with_inv_pdf.data)).pages) == 2

    # Send via CaliSIGN -> frozen artifact has 2 pages (CO + supplier invoice)
    fp = change_order_review_fingerprint(
        co,
        on_file_signer_name="Bart Geleynse",
        on_file_signer_email="bart@example.com",
    )
    send_resp = mobile.post(
        f"/co-review/{token}/send",
        data={
            "signer_name": "Bart Geleynse",
            "signer_email": "bart@example.com",
            "confirm_ready": "yes",
            "review_fingerprint": fp,
            "expiry_days": "7",
        },
    )
    assert send_resp.status_code == 200
    req = SigningRequest.query.order_by(SigningRequest.id.desc()).first()
    frozen_bytes = retrieve_frozen_artifact_bytes(req.frozen_artifact)
    assert len(PdfReader(BytesIO(frozen_bytes)).pages) == 2

    # After send, office toggle route is locked and cannot turn it off
    lock_resp = client.post(
        f"/project-controls/change-orders/{co.id}/toggle-receipts",
        data={},
        follow_redirects=True,
    )
    assert lock_resp.status_code == 200
    assert "attachments are locked" in lock_resp.get_data(as_text=True)
    assert get_include_receipts_and_invoices(co) is True


def test_persistent_review_status_history_entries_and_fixed_back_link(app, client, tmp_path):
    from app.models.user import User

    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path)
    app.config["OUTGOING_DOCUMENT_CC"] = "ben@brayman.ca,joel@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_NAME"] = "Ben"

    user = User.query.first()
    if user is None:
        user = User(
            email="joel@brayman.ca",
            name="Joel",
            organization_id="ORG-001",
            role="admin",
            is_active=True,
        )
        user.set_password("test-password")
        db.session.add(user)
        db.session.commit()

    _cust, project = _make_client_and_project()
    co = create_change_order(
        project=project,
        title="Skylight framing CO",
        tax_percent=13,
    )
    add_change_order_item(co, description="Skylight curb", quantity=1, unit="ls", unit_price=850)

    # 1. Before sending to Ben: no persistent review banner, and Back button fixed to CO list
    initial_html = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert 'data-co-review-status=' not in initial_html
    assert 'data-back-fixed="/project-controls/change-orders"' in initial_html

    # 2. First send to Ben -> persistent "Sent to Ben for Review" + History entry
    client.post(f"/project-controls/change-orders/{co.id}/send-review-notice", follow_redirects=False)
    after_first = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert 'data-co-review-status="sent_to_ben"' in after_first
    assert "Emailed to Ben for Review and Approval - waiting for Ben" in after_first
    hist_first = client.get(f"/project-controls/change-orders/{co.id}?tab=history").get_data(as_text=True)
    assert "Sent to Ben for Review" in hist_first

    # 3. Resend to Ben -> persistent "Resent to Ben for Review" + History entry
    client.post(f"/project-controls/change-orders/{co.id}/send-review-notice", follow_redirects=False)
    after_resend = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert 'data-co-review-status="resent_to_ben"' in after_resend
    assert "Re-emailed to Ben for Review and Approval - waiting for Ben" in after_resend
    hist_resend = client.get(f"/project-controls/change-orders/{co.id}?tab=history").get_data(as_text=True)
    assert "Resent to Ben for Review" in hist_resend

    # 4. Ben sends to customer -> persistent "Sent to Bart Geleynse by Ben on ..."
    token = build_review_token(co, reviewer_email="ben@brayman.ca", reviewer_name="Ben", creator_user_id=user.id)
    fp = change_order_review_fingerprint(
        co,
        on_file_signer_name="Bart Geleynse",
        on_file_signer_email="bart@example.com",
    )
    mobile = app.test_client()
    send_resp = mobile.post(
        f"/co-review/{token}/send",
        data={
            "signer_name": "Bart Geleynse",
            "signer_email": "bart@example.com",
            "confirm_ready": "yes",
            "review_fingerprint": fp,
            "expiry_days": "7",
        },
    )
    assert send_resp.status_code == 200
    after_customer = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert 'data-co-review-status="sent_to_customer"' in after_customer
    assert "Sent to Bart Geleynse by Ben on " in after_customer

    # 5. If customer email was blocked/failed (overlay says "Email not sent"), do not claim "Sent to"
    from app.models.signing import SigningRequest
    from app.models.transactional_message import STATUS_SKIPPED_ALLOWLIST, TransactionalMessage

    req = SigningRequest.query.order_by(SigningRequest.id.desc()).first()
    signing_msg = (
        TransactionalMessage.query.filter_by(related_id=str(req.id))
        .order_by(TransactionalMessage.id.desc())
        .first()
    )
    assert signing_msg is not None
    signing_msg.status = STATUS_SKIPPED_ALLOWLIST
    db.session.commit()
    after_blocked = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert 'data-co-review-status="send_failed"' in after_blocked
    assert "Customer email not sent to Bart Geleynse" in after_blocked
    assert "Sent to Bart Geleynse by Ben on " not in after_blocked


def test_other_company_does_not_inherit_installation_reviewer_name(app):
    from app.services.change_order_review import resolve_reviewer

    with app.app_context():
        app.config.update(CHANGE_ORDER_REVIEWER_NAME="Default reviewer", CHANGE_ORDER_REVIEWER_EMAIL="")
        assert resolve_reviewer(organization_id="ORG-002") == (None, "the reviewer")
        assert resolve_reviewer(organization_id="ORG-002", explicit_name="Sam") == (None, "Sam")
        assert resolve_reviewer()[1] == "Default reviewer"


def test_change_order_pdf_uses_only_the_issuing_company(app):
    from app.models.organization import Organization
    from app.project_controls.pdf import generate_change_order_pdf
    from app.services.change_order_review import _organization_name

    org = "ORG-CEDAR"
    db.session.add(Organization(id=org, display_name="Cedar & Pine", legal_name="Cedar Ltd."))
    db.session.commit()
    _, project = _make_client_and_project(org)
    order = create_change_order(project=project, title="Synthetic work", organization_id=org)
    reader = PdfReader(generate_change_order_pdf(order))
    assert reader.metadata.author == "Cedar & Pine"
    assert _organization_name(org) == "Cedar & Pine"
    assert _organization_name("ORG-MISSING") == "Contractor"
    for page in reader.pages:
        assert "Cedar & Pine" in page.extract_text()
        assert "Brayman" not in page.extract_text() and not page.images
