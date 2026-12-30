"""Supplier price comparison shows only standing quotes: a withdrawn or superseded request, an expired quote or a different
unit never decides "lowest"; another company's quotes never appear. Synthetic only."""
from __future__ import annotations

from datetime import timedelta

from app.models import SupplierRequestShare
from app.services.local_time import local_today
from app.services.quote_comparison import compare_responses, live_records
from tests.test_supplier_hub import DEFAULT_ORGANIZATION_ID, _setup, app, client, db  # noqa: F401


def _share(project, account, number, status, org=DEFAULT_ORGANIZATION_ID):
    row = SupplierRequestShare(organization_id=org, project_id=project.id, supplier_id=account.supplier_id,
                               contractor_supplier_account_id=account.id, number=number, request_kind="MATERIAL",
                               source_kind="DECK_TAKEOFF", source_ref="REQ-1", shared_json={"lines": []}, status=status, sent_by_name="Test")
    db.session.add(row)
    db.session.commit()
    return row


def _rec(number, net, *, unit="EA", valid=None, source="BMR"):
    return {"response_id": number, "source": source, "supplier_share_number": number, "valid_until": valid,
            "recordable_quoted_total": str(float(net) * 10),
            "rows": [{"key": "framing.studs", "description": "10 studs", "purchasing_quantity": 10, "purchasing_unit": unit,
                      "net_price": net, "line_value": str(float(net) * 10), "answers": {"sku": "S-" + number}}]}


def test_withdrawn_superseded_and_other_company_quotes_are_not_compared(app, client):
    project, _other, account = _setup()
    _share(project, account, "SRQ-1", "RETURNED")
    _share(project, account, "SRQ-2", "WITHDRAWN")
    _share(project, account, "SRQ-3", "SUPERSEDED")
    records = [_rec("SRQ-1", "4.00"), _rec("SRQ-2", "1.00"), _rec("SRQ-3", "0.50"), _rec("SRQ-X", "0.10")]
    kept = live_records(DEFAULT_ORGANIZATION_ID, project.id, records)
    assert [r["supplier_share_number"] for r in kept] == ["SRQ-1"]   # SRQ-X has no share of this company at all
    assert live_records("ORG-002", project.id, records) == []         # another company sees none of this company's quotes


def test_an_expired_quote_or_a_different_unit_is_never_marked_lowest(app, client):
    soon = (local_today() + timedelta(days=5)).isoformat()
    gone = (local_today() - timedelta(days=1)).isoformat()
    out = compare_responses([_rec("A", "4.00", valid=soon), _rec("B", "3.00", valid=gone, source="KBC"), _rec("C", "3.50", valid=soon, source="TIM")])
    cells = out["lines"][0]["cells"]
    assert out["suppliers"][1]["expired"] and not out["suppliers"][0]["expired"]
    assert cells[2]["lowest"] and not cells[1]["lowest"] and not cells[0]["lowest"]   # the live 3.50, not the expired 3.00
    mixed = compare_responses([_rec("A", "4.00", unit="EA"), _rec("B", "3.00", unit="BDL", source="KBC")])
    assert mixed["lines"][0]["unit_mismatch"] and not any(c["lowest"] for c in mixed["lines"][0]["cells"].values())


def test_the_page_names_expired_quotes_and_mixed_units_and_changes_nothing(app, client):
    project, _other, account = _setup()
    _share(project, account, "SRQ-1", "RETURNED")
    from app.services.deck_takeoff import storage
    gone = (local_today() - timedelta(days=2)).isoformat()
    for number, net, unit, valid in (("SRQ-1", "4.00", "EA", gone), ):
        storage.save_response(DEFAULT_ORGANIZATION_ID, project.id, {**_rec(number, net, unit=unit, valid=valid), "stage": "IMPORTED"}, None)
    before = SupplierRequestShare.query.count()
    page = client.get(f"/projects/{project.id}/supplier-quote-comparison")
    assert page.status_code == 200 and b"data-expired" in page.data
    assert SupplierRequestShare.query.count() == before


def _page(project, records):
    from flask import render_template

    from app.services.quote_comparison import compare_responses
    return render_template("suppliers/quote_comparison.html", project=project, comparison=compare_responses(records))


def test_each_supplier_cell_says_its_own_quantity_and_unit_when_bases_differ(app, client):
    project, _o, _a = _setup()
    soon = (local_today() + timedelta(days=5)).isoformat()
    gone = (local_today() - timedelta(days=1)).isoformat()

    def rec(number, net, unit, qty, valid):
        r = _rec(number, net, unit=unit, valid=valid, source=number)
        r["rows"][0]["purchasing_quantity"] = qty
        return r

    records = [rec("LIVE-A", "50.00", "EA", 10, soon), rec("LIVE-B", "51.00", "EA", 10, soon), rec("OLD-C", "1.00", "BDL", 1, gone)]
    out = compare_responses(records)
    line = out["lines"][0]
    assert line["bases_differ"] and not line["unit_mismatch"]          # the two live prices share a basis: they are still ranked
    assert [i for i, c in line["cells"].items() if c["lowest"]] == [0]  # the live $50, never the expired $1 bundle
    with app.test_request_context():
        html = _page(project, records)
    assert html.count("<small>Lowest</small>") == 1 and "$50.00" in html
    assert "$500.00" in html
    assert "data-bases-differ" in html and "differs by supplier" in html
    assert "per BDL, for 1 BDL (expired)" in html                      # the expired $1 bundle keeps its own label
    assert html.count("per EA, for 10 EA") == 2                         # the live prices say what they are per
    assert "1 BDL</td>" not in html                                     # no single Qty label borrowed from the last supplier
    assert html.count('data-label="') >= 4                              # cells carry labels for the phone layout (stacked table)
    same = compare_responses([rec("A", "4.00", "EA", 10, soon), rec("B", "3.50", "EA", 10, soon)])
    assert not same["lines"][0]["bases_differ"]
    with app.test_request_context():
        assert "10 EA" in _page(project, [rec("A", "4.00", "EA", 10, soon), rec("B", "3.50", "EA", 10, soon)])

    boxed = [rec("BOX", "50.00", "BOX", 1, soon), rec("EACH", "6.00", "EA", 10, soon)]  # live and mixed: no ranking, but each says what it is per
    mixed = compare_responses(boxed)["lines"][0]
    assert mixed["unit_mismatch"] and not any(c["lowest"] for c in mixed["cells"].values())
    with app.test_request_context():
        html = _page(project, boxed)
    assert "per BOX, for 1 BOX" in html and "per EA, for 10 EA" in html and "data-unit-mismatch" in html


def test_the_comparison_stacks_on_a_phone_and_stays_a_table_on_a_desktop(app, client):
    project, _o, account = _setup()
    _share(project, account, "SRQ-1", "RETURNED")
    from app.services.deck_takeoff import storage
    soon = (local_today() + timedelta(days=5)).isoformat()
    storage.save_response(DEFAULT_ORGANIZATION_ID, project.id, {**_rec("SRQ-1", "4.00", valid=soon), "stage": "IMPORTED"}, None)
    html = client.get(f"/projects/{project.id}/supplier-quote-comparison").get_data(as_text=True)
    assert "pd-stack" in html and "css/supplier-hub.css" in html and 'data-label="' in html
    css = open("app/static/css/supplier-hub.css").read()
    assert "@media (max-width: 640px)" in css and ".pd-stack td[data-label]::before" in css   # the phone rule that stacks it
    assert "<thead>" in html                                                                    # the desktop table keeps its header row


def test_the_same_unit_at_different_quantities_names_each_quantity_and_still_ranks_the_unit_price(app, client):
    project, _o, _a = _setup()
    soon = (local_today() + timedelta(days=5)).isoformat()

    def rec(number, net, qty):
        r = _rec(number, net, unit="EA", valid=soon, source=number)
        r["rows"][0]["purchasing_quantity"] = qty
        return r

    records = [rec("SEVEN", "5.00", 7), rec("EIGHT", "4.50", 8)]
    line = compare_responses(records)["lines"][0]
    assert line["bases_differ"] and not line["unit_mismatch"]              # one unit, two quantities
    assert [i for i, c in line["cells"].items() if c["lowest"]] == [1]    # the unit price is still comparable
    with app.test_request_context():
        html = _page(project, records)
    assert "per EA, for 7 EA" in html and "per EA, for 8 EA" in html and "differs by supplier" in html


def test_validity_and_expiry_show_for_every_supplier_on_a_phone_and_long_names_are_shortened(app, client):
    project, _o, _a = _setup()
    soon = (local_today() + timedelta(days=5)).isoformat()
    gone = (local_today() - timedelta(days=3)).isoformat()
    long_name = "Extraordinarily Long Lumber and Building Supply Company of Greater Winchester Ontario (Synthetic)"
    records = [_rec("SRQ-0001", "50.00", valid=soon, source=f"entered in CalibraytAI by the supplier ({long_name}, SRQ-0001)"),
               _rec("SRQ-0002", "51.00", valid=gone, source="entered in CalibraytAI by the supplier (KBC, SRQ-0002)")]
    with app.test_request_context():
        html = _page(project, records)
    # thead is hidden at 640px, so the date must live in the cell and the totals row too, for every supplier
    assert html.count("data-cell-validity") == 2 and html.count("data-total-validity") == 2
    assert f"valid to {soon}" in html and f"expired {gone}" in html
    assert html.count(f"valid to {soon}") >= 3 and html.count(f"expired {gone}") >= 3   # header, cell, total
    # the long text is shortened to supplier and request number, the full source stays in the title
    assert f'data-label="{long_name}, SRQ-0001"' in html and html.count("entered in CalibraytAI") == 2   # only the two header titles keep the long form
    assert "overflow-wrap: anywhere" in html and "flex-wrap: wrap" in html               # long names wrap, prices are never clipped
