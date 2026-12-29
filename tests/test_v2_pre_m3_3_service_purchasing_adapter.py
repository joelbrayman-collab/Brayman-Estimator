"""PRE-M3-3 adapter on the CURRENT schema, no migration: it reads existing project purchasing rows as ONE project target in their
company, refuses every service-call step (nothing can be written through it on a live schema), and the project purchasing code is
untouched. Synthetic. Zero skips."""
from __future__ import annotations

import pytest

from app.services import service_purchasing as SP
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401
from tests.test_v2_pre_m3_3_service_purchasing_rehearsal import _call, _material, _project_chain, _supplier


def test_existing_project_rows_read_as_one_project_target_and_service_steps_are_off(app):
    owner = _owner()
    account, material = _supplier(), _material()
    p, po = _project_chain(owner, account, material)
    from app.models import SupplierPurchaseOrder
    from app.models.field_operations import DeliveryConfirmation
    from app.models.material_requirement import MaterialRequirement
    from app.models.direct_cost_actual import ProjectDirectCostActual
    for row in (SupplierPurchaseOrder.query.one(), po.share, DeliveryConfirmation.query.one(), MaterialRequirement.query.one(),
                ProjectDirectCostActual.query.one()):
        t = SP.target_of(row)
        assert (t.kind, t.id, t.organization_id) == ("PROJECT", p.id, ORG)
        assert t.columns() == {"project_id": p.id, "service_work_order_id": None}
    assert SP.available() is False
    w = _call()
    t = SP.one_target(organization_id=ORG, service_work_order_id=w.id)
    for step in (lambda: SP.add_requirement(t, user=owner, canonical_material_id=material.id, quantity=1, uom="EA"),
                 lambda: SP.commitment_summary(t)):
        with pytest.raises(SP.ServicePurchasingError, match="not switched on"):
            step()
    with pytest.raises(SP.ServicePurchasingError, match="exactly one"):
        SP.one_target(organization_id=ORG, project_id=p.id, service_work_order_id=w.id)
    with pytest.raises(SP.ServicePurchasingError, match="exactly one"):
        SP.one_target(organization_id=ORG)
    with pytest.raises(SP.ServicePurchasingError, match="not found in this company"):
        SP.one_target(organization_id="ORG-OTHER", project_id=p.id)
    with pytest.raises(SP.ServicePurchasingError, match="existing purchasing screens|not switched on"):
        SP.add_requirement(SP.one_target(organization_id=ORG, project_id=p.id), user=owner, canonical_material_id=material.id, quantity=1, uom="EA")
