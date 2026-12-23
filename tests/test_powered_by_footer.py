"""Customer-facing CaliSIGN documents (change orders, proposals) carry a 'Powered by CalibraytAI' footer."""
from pathlib import Path

from app import db
from app.project_controls.pdf import generate_change_order_pdf
from app.project_controls.services import create_change_order
from tests.test_change_order_review_workflow import _make_client_and_project, _pdf_text, app  # noqa: F401


def test_change_order_pdf_has_powered_by_footer(app):
    _, project = _make_client_and_project()
    co = create_change_order(project=project, title="Footer check", description="x", tax_percent=13)
    pdf = generate_change_order_pdf(co).getvalue()
    assert "Powered by CalibraytAI" in _pdf_text(pdf)


def test_proposal_pdf_source_has_footer():
    root = Path(__file__).resolve().parents[1]
    assert "Powered by CalibraytAI" in (root / "app/services/proposal_pdf_navy.py").read_text()  # the proposal PDF is built there since 23 Dec 2026
