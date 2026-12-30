"""Public proposal chrome follows the document, independent of the viewer."""
from dataclasses import replace

import pytest

from app.routes import proposal_link
from tests.test_proposal_client_acceptance import app, _sent


@pytest.mark.parametrize("display", ["Harbour Electric", ""])
def test_public_link_uses_issuing_brand_even_for_anonymous_reader(app, monkeypatch, display):
    _, _, proposal, sent = _sent("EST-IDENTITY-705")
    original = proposal_link.get_proposal_brand_render_context(proposal)
    brand = replace(original, organization_id="ORG-705", customer_facing_name=display,
                    legal_name="Harbour Electric Ltd", logo_sha256=None)
    monkeypatch.setattr(proposal_link, "get_proposal_brand_render_context", lambda proposal: brand)
    response = app.test_client().get(sent.path)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    name = display or brand.legal_name
    assert f"Preview | {name}</title>" in html
    assert f"Proposal from {name}" in html
    assert f"Questions? Contact {name}" in html
    assert f"{name} will then send the contract" in html
