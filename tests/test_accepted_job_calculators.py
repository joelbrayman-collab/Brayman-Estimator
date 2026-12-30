"""Accepted proposals keep their estimate even on older jobs without a lock flag."""
import pytest

from app import db
from app.models import EstimateVersion, EstimateLineItem
from app.services import estimate_labour_hours as labour
from tests.test_accounting_quickbooks import app, people, job, OFFICE, ORG, login_office_user


def test_accepted_estimate_has_no_labour_write_or_calculator_shortcut(app, people, job):
    version = db.session.get(EstimateVersion, job["proposal"].estimate_version_id)
    item = labour.rows(version)[0]["item"]
    before = EstimateLineItem.query.count()
    with pytest.raises(labour.LabourHoursError, match="change order"):
        labour.save_hours(version, organization_id=ORG, hours_by_item={item.id: "2"},
                          actor="Synthetic office", override_rate="50", override_reason="Test")
    assert EstimateLineItem.query.count() == before
    client = app.test_client()
    login_office_user(client, OFFICE[0], OFFICE[1])
    jobs = client.get("/useful-calculators/projects").get_data(as_text=True)
    assert "Create Change Order" in jobs and 'data-uc-tool="labour-hours"' not in jobs
    url = f"/estimates/{version.estimate_id}/versions/{version.id}/labour-hours"
    response = client.post(url, data={f"hours_{item.id}": "2"}, follow_redirects=True)
    assert b"Create Change Order" in response.data and b"Save labour hours" not in response.data
    assert EstimateLineItem.query.count() == before


def test_accepted_job_metadata_does_not_reopen_version(app, people, job):
    from app.services.estimate_approval import EstimateApprovalError
    from app.services.estimates import unlock_version

    version = db.session.get(EstimateVersion, job["proposal"].estimate_version_id)
    estimate = version.estimate
    old_title, old_profit = estimate.title, version.profit_percent
    client = app.test_client()
    login_office_user(client, OFFICE[0], OFFICE[1])
    root = f"/estimates/{estimate.id}"
    form = client.get(root + "/edit").get_data(as_text=True)
    assert 'name="profit_percent"' not in form and 'select name="project_id"' not in form
    assert "Create Change Order" in form
    data = dict(project_id=estimate.project_id, estimate_number=estimate.estimate_number,
                status=estimate.status, title="Updated title")
    stale = client.post(root + "/edit", data=dict(data, profit_percent="80"))
    assert b"Changes were not saved" in stale.data
    db.session.refresh(estimate)
    db.session.refresh(version)
    assert (estimate.title, version.profit_percent) == (old_title, old_profit)
    with pytest.raises(EstimateApprovalError, match="change order"):
        unlock_version(version)
    saved = client.post(root + "/edit", data=data, follow_redirects=True)
    assert b"Updated title" in saved.data and b"Proposal accepted" in saved.data
    assert b"Unlocked" not in saved.data and b">Lock</button>" not in saved.data
    assert version.profit_percent == old_profit


@pytest.mark.parametrize("kind,fields", [
    ("footing", dict(unit_system="imperial", footing_length="20", footing_width="2",
                     footing_thickness="12", waste_percent="0")),
    ("framing", dict(length_ft="10", height_ft="8", spacing_in="16", stud_size="2x4",
                     top_plate_count="2", bottom_plate_count="1", waste_percent="10",
                     plate_stock_length_ft="16")),
])
def test_accepted_trade_calculator_preserves_input_and_rejects_stale_review(app, people, job, kind, fields):
    from app.models.calculation_estimate_mapping import CalculationResultIntake

    version = db.session.get(EstimateVersion, job["proposal"].estimate_version_id)
    url = f"/estimates/{version.estimate_id}/versions/{version.id}/{kind}-quantities"
    client = app.test_client()
    login_office_user(client, OFFICE[0], OFFICE[1])
    before = CalculationResultIntake.query.count(), EstimateLineItem.query.count()
    for response in (client.get(url), client.post(url, data=dict(fields, action="review"))):
        assert response.status_code == 200
        assert b"Create Change Order" in response.data
        assert b'value="review"' not in response.data
    assert b"change order for changes" in response.data
    assert b'value="20"' in response.data if kind == "footing" else b'value="2x4"' in response.data
    assert (CalculationResultIntake.query.count(), EstimateLineItem.query.count()) == before


def test_accepted_icf_stale_review_keeps_results_and_offers_change_order(app, people, job):
    from app.models.calculation_estimate_mapping import CalculationResultIntake

    version = db.session.get(EstimateVersion, job["proposal"].estimate_version_id)
    url = f"/estimates/{version.estimate_id}/versions/{version.id}/wall-form-quantities"
    client = app.test_client()
    login_office_user(client, OFFICE[0], OFFICE[1])
    before = CalculationResultIntake.query.count(), EstimateLineItem.query.count()
    for action in ("calculate", "review"):
        page = client.post(url, data=dict(action=action, manufacturer_id="logix", corner_90="0",
                                         corner_45="0", net_wall_area="1523", labour_hours="12"))
        assert page.status_code == 200
        assert b"Create Change Order" in page.data and b"37.623741" in page.data
        assert b'value="review"' not in page.data and b'value="1523"' in page.data
        assert (b"were not added" in page.data) == (action == "review")
        assert (CalculationResultIntake.query.count(), EstimateLineItem.query.count()) == before


def test_stored_calculation_actions_stay_with_the_reviewed_version(app, people, job):
    from tests.test_calculation_estimate_mapping import (
        _estimate, _load, _cost_item, _review, ingest_contract_result,
    )

    accepted = db.session.get(EstimateVersion, job["proposal"].estimate_version_id)
    draft, section = _estimate(accepted.estimate.project)
    version = draft.current_version
    item = _cost_item(code="ready_mix", unit="m3")
    payload = _load("thickened-edge-slab.example.json")
    payload["quantities"].append(dict(code="placement_labour", quantity="3", unit_code="ea",
                                      label="Placement labour"))
    intake = ingest_contract_result(organization_id=ORG, estimate_version_id=version.id,
                                    payload=payload, actor="Synthetic")
    concrete = _review(intake, "total_concrete")
    labour_row = _review(intake, "placement_labour")
    initial = EstimateLineItem.query.count()
    client = app.test_client()
    login_office_user(client, OFFICE[0], OFFICE[1])

    def apply_actions(v):
        root = f"/estimates/{v.estimate_id}/versions/{v.id}/calculations/quantities"
        for row, action in ((concrete, "confirm"), (labour_row, "defer-labour")):
            result = client.post(f"{root}/{row.id}/{action}", data=dict(
                section_id=section.id, intake_id=intake.id, target=f"cost_item:{item.id}"))
            assert result.status_code == 302
            db.session.refresh(row)

    apply_actions(accepted)
    assert concrete.status == labour_row.status == "open"
    assert EstimateLineItem.query.count() == initial
    apply_actions(version)
    assert concrete.status == "confirmed" and labour_row.status == "labour_deferred"
    assert EstimateLineItem.query.count() == initial + 1


def test_accepted_project_result_offers_change_order_and_refuses_a_stale_send(app, people, job):
    from app.models.calculation_estimate_mapping import CalculationResultIntake
    from app.services.guided_estimating import version_is_editable
    from tests.test_calculation_estimate_mapping import _load

    version = db.session.get(EstimateVersion, job["proposal"].estimate_version_id)
    assert not version_is_editable(version)
    client = app.test_client()
    login_office_user(client, OFFICE[0], OFFICE[1])
    response = client.post("/calculators/link-project", json=dict(
        project_id=version.estimate.project_id, calculator="concrete", summary="Synthetic slab",
        result_text="Synthetic slab", payload=_load("thickened-edge-slab.example.json")))
    url = response.get_json()["review_url"]
    before = CalculationResultIntake.query.count(), EstimateLineItem.query.count()
    for page in (client.get(url), client.post(url + "/send", follow_redirects=True)):
        assert b"Create Change Order" in page.data and b"data-send-review" not in page.data
        assert (CalculationResultIntake.query.count(), EstimateLineItem.query.count()) == before
