"""The proposal PDF in Joel's approved navy design (23 Dec 2026): pages, chrome, sign-off, office copy."""
import os
from io import BytesIO

from pypdf import PdfReader

from app.services.proposal_pdf import generate_proposal_pdf
from app.services.proposal_pdf_navy import _group_title
from tests.test_proposal_pdf import app, client, estimate, project, proposal, template  # noqa: F401 (fixtures)


def _pages(pdf_bytes):
    return [(p.extract_text() or "") for p in PdfReader(BytesIO(pdf_bytes)).pages]


def test_navy_page_set_follows_the_approved_layout(proposal):
    pdf = generate_proposal_pdf(proposal).getvalue()
    if os.environ.get("NAVY_SAMPLE"):  # a look at the real thing: NAVY_SAMPLE=/tmp/x.pdf pytest ...
        open(os.environ["NAVY_SAMPLE"], "wb").write(pdf)
    pages = _pages(pdf)
    number = proposal.proposal_number
    assert f"CONSTRUCTION ESTIMATE / {number}" in pages[0] and "Prepared for" in pages[0]
    assert "TOTAL ESTIMATE" in pages[0] and "Project information" in pages[0]
    joined = "\n".join(pages)
    assert "01 / DETAILED SCOPE" in joined
    assert "Estimate summary" in joined and "Grand total" in joined and "Subtotal" in joined
    assert "COMMERCIAL TERMS" in joined and "Payment & acceptance" in joined
    assert "SIGN-OFF" in pages[-1] and "Accept this proposal" in pages[-1]
    assert f"accept proposal {number} online" in pages[-1]
    assert "Sign & Accept" in pages[-1] and "Decline this proposal" in pages[-1]


def test_navy_chrome_is_on_every_page_with_two_digit_page_numbers(proposal):
    pages = _pages(generate_proposal_pdf(proposal).getvalue())
    assert len(pages) >= 4
    for index, text in enumerate(pages, start=1):
        assert "Powered by CalibraytAI" in text and proposal.proposal_number in text
        assert "411 St. John Street" in text
        assert f"{index:02d}" in text


def test_office_copy_line_only_on_a_copy_that_was_not_issued(proposal):
    plain = "\n".join(_pages(generate_proposal_pdf(proposal).getvalue()))
    office = _pages(generate_proposal_pdf(proposal, office_copy=True).getvalue())
    assert "OFFICE COPY" not in plain
    assert all("OFFICE COPY" in page and "NOT ISSUED" in page for page in office)


def test_the_pdf_route_marks_an_unissued_proposal_as_an_office_copy(client, proposal):
    text = "\n".join(_pages(client.get(f"/proposals/{proposal.id}/pdf").data))
    assert "OFFICE COPY" in text


def test_invariant_pdf_is_byte_for_byte_repeatable(proposal):
    first = generate_proposal_pdf(proposal, invariant=True).getvalue()
    second = generate_proposal_pdf(proposal, invariant=True).getvalue()
    assert first == second


def test_signoff_wording_says_ready_to_start_not_a_start_date(proposal):
    last = _pages(generate_proposal_pdf(proposal).getvalue())[-1]
    assert "Tell us when you will be ready" in last
    assert "Ready to start on" in last
    assert "schedule the work" in last
    assert "Choose your start date" not in last


def test_group_title_joins_section_names():
    class S:
        def __init__(self, name):
            self.name = name

    assert _group_title([S("Roofing"), S("Windows"), S("Exterior doors")]) == "Roofing, windows & exterior doors"
    assert _group_title([S("Wall framing")]) == "Wall framing"
    assert _group_title([]) == "Detailed scope"
