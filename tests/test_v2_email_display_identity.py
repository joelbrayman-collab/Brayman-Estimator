"""Synthetic display checks only. No delivery or recipient changes."""
import pytest
from app.services import transactional_email as mail
from tests.test_change_order_review_workflow import app

pytestmark = pytest.mark.no_office_auth


def test_countersign_text_names_the_right_company():
    subject, body = mail._render(mail.TEMPLATE_SIGNING_ALERT, {
        "organization_id": "ORG-704", "organization_name": "Cedar Electrical",
        "needs_countersignature": True,
    })
    assert "Cedar Electrical" in subject and "Cedar Electrical countersigns" in body
    assert "Brayman" not in body


@pytest.mark.parametrize("name", ["Cedar Electrical", "Brayman Road Electric", ""])
def test_no_profile_does_not_inherit_first_company_footer_or_logo(app, name, monkeypatch):
    monkeypatch.setitem(app.config, "TRANSACTIONAL_REPLY_TO", "first@example.invalid")
    monkeypatch.setitem(app.config, "TRANSACTIONAL_FROM_NAME", "Brayman Construction")
    variables = {"organization_id": "ORG-704", "organization_name": name}
    html, images = mail._render_html(mail.TEMPLATE_PROPOSAL_INVITATION, variables, "Test")
    assert html and (name or "Your contractor") in html
    assert "first@example.invalid" not in html and "Built on Trust" not in html
    assert "Brayman Construction" not in html and not images


@pytest.mark.parametrize("reviewer", ["", "the reviewer", "Riley"])
def test_change_order_review_uses_only_named_reviewer_and_no_assumed_copies(app, reviewer):
    variables = dict(organization_id="ORG-704", organization_name="Cedar Electrical",
                     reviewer_name=reviewer, review_url="https://example.invalid/review",
                     client_name="Synthetic Client", co_number="CO-704")
    subject, text = mail._render(mail.TEMPLATE_CO_REVIEW_NOTICE, variables)
    html, _ = mail._render_html(mail.TEMPLATE_CO_REVIEW_NOTICE, variables, subject)
    assert html and "Cedar Electrical" in subject
    for body in (text, html):
        assert "Ben" not in body and "Joel" not in body and "iPhone" not in body
        assert "Hi the reviewer" not in body
        assert ("Hi Riley," if reviewer == "Riley" else "Hello,") in body
        assert variables["review_url"] in body and "No password is needed" in body
        assert "Synthetic Client" in body
