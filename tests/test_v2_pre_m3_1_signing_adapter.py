"""PRE-M3-1 adapter, non-destructive: the SigningSource value object reads REAL signing requests made by the existing
quotation and internal-approval flows on the CURRENT schema, with no migration. The project case behaves exactly as today."""
from __future__ import annotations

import pytest

from app.models.signing import SigningRequest
from app.services import quotation_signing as Q
from app.services import signing_source as SS
from tests.test_customer_estimate_approval import CUSTOMER
from tests.test_internal_approval_calisign import env  # noqa: F401 - fixture
from tests.test_quotation_signing import _authorize, _user


def test_real_quotation_request_reads_as_one_project_source_in_its_company(env):
    project, proposal, _rev = _authorize(env)
    request = Q.create_quotation_request(proposal, user=_user(), invited_name=CUSTOMER[0], invited_email=CUSTOMER[1])
    source = SS.from_request(request)
    assert (source.kind, source.id, source.organization_id) == ("PROJECT", project.id, request.organization_id)
    assert source.allowed_for("QUOTATION") and source.allowed_for("CONTRACT")
    assert source.columns() == {"project_id": project.id, "service_work_order_id": None, "quick_quote_id": None}
    assert SS.project_of(request).id == project.id


def test_every_existing_signing_request_has_exactly_one_project_source(env):
    project, proposal, _rev = _authorize(env)
    Q.create_quotation_request(proposal, user=_user(), invited_name=CUSTOMER[0], invited_email=CUSTOMER[1])
    rows = SigningRequest.query.all()
    assert rows
    for row in rows:  # old data satisfies the M3 one-source rule before any migration
        assert SS.from_request(row).kind == "PROJECT"


def test_other_company_cannot_resolve_the_source_and_wrong_family_is_refused(env):
    project, proposal, _rev = _authorize(env)
    with pytest.raises(SS.SigningSourceError, match="not found in this company"):
        SS.one_source(organization_id="ORG-OTHER", project_id=project.id)
    with pytest.raises(SS.SigningSourceError):
        SS.SigningSource(kind="QUICK_QUOTE", id=1, organization_id="x").require_family("CONTRACT")
    with pytest.raises(SS.SigningSourceError):
        SS.SigningSource(kind="BOGUS", id=1, organization_id="x")
