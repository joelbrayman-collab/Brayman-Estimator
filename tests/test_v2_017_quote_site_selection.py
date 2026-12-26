"""V2-017: the job site is chosen from the quote and returns to the quote. Synthetic data only."""
from __future__ import annotations

from app import db
from app.models.company_admin import ClientLocation
from tests.test_v2_016_proposal_recipient import _ready
from tests.test_brayman_v1_interim_contract import app, client  # noqa: F401


def test_the_site_is_chosen_from_the_quote_and_returns_to_the_quote_and_never_leaves_the_site(app, client):
    project, proposal = _ready(client)
    site = ClientLocation(organization_id=project.organization_id, client_id=project.client_id, label="Warehouse",
                          street_address="2 Dock St", city="Guelph", province_state="ON", is_service=True)
    db.session.add(site); db.session.commit()
    back = f"/proposals/{proposal.id}"
    page = client.get(back).get_data(as_text=True)
    assert "data-proposal-job-site" in page and "None chosen" in page
    assert f"/projects/{project.id}/site?next=" in page
    chooser = client.get(f"/projects/{project.id}/site?next={back}").get_data(as_text=True)
    assert f'name="next" value="{back}"' in chooser and "Warehouse" in chooser
    r = client.post(f"/projects/{project.id}/site", data={"site_id": str(site.id), "next": back})
    assert r.status_code == 302 and r.headers["Location"].endswith(back)
    assert "Warehouse" in client.get(back).get_data(as_text=True)
    for evil in ("https://evil.example/x", "//evil.example/x"):
        r = client.post(f"/projects/{project.id}/site", data={"site_id": str(site.id), "next": evil})
        assert r.status_code == 302 and "evil.example" not in r.headers["Location"]
