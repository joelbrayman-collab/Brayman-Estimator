"""Training copy for a provisioned second company."""
import pytest
from tests.test_field_crew_training import _get, _post
from tests.test_v2_005_second_company_roles import app, world, _client_for

pytestmark = pytest.mark.no_office_auth


def test_second_company_office_guide_and_feedback(app, world, monkeypatch):
    monkeypatch.setitem(app.config, "TRAINING_ENVIRONMENT", True)
    client = _client_for(app, world["admin"])
    assert _post(client, "/training/register", data={"role": "OWNER"}).status_code == 302
    home = _get(client, "/training").get_data(as_text=True)
    assert "data-ben-guide-link" in home
    guide = _get(client, "/training/ben-guide").get_data(as_text=True)
    assert "Practical Onboarding" in guide
    saved = _post(client, "/training/ben-guide/feedback", data={"body": "Synthetic note"},
                  follow_redirects=True).get_data(as_text=True)
    assert "Synthetic note" in saved
    for page in (home, guide, saved):
        assert "Brayman" not in page and "Ben's" not in page and "Joel" not in page
