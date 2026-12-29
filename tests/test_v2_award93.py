"""Concrete award, cancel and retry: one concrete request is never ordered twice, and after a cancel the office can place it again
or send it to another supplier. Synthetic only."""
from __future__ import annotations

from datetime import timedelta

from flask import g

from app.models import SupplierPurchaseOrder, SupplierRequestShare
from app.services.local_time import local_today
from tests.test_supplier_hub import (SIGN, DEFAULT_ORGANIZATION_ID, _give_sign_in, _setup, _supplier_client, _tomlinson,  # noqa: F401
                                     allow_early_order, app, client, db)


def _sent_and_ordered(client, app):
    project, _other, bmr = _setup()
    tomlinson = _tomlinson()
    _give_sign_in(client, tomlinson)
    delivery = (local_today() + timedelta(days=7)).isoformat()
    client.post(f"/projects/{project.id}/concrete-requests", data={
        "volume_m3": "4.5", "strength_mpa": "32", "delivery_date": delivery, "placement": "Chute",
        "contractor_supplier_account_id": tomlinson.id})
    share = SupplierRequestShare.query.one()
    darcy = _supplier_client(app)
    darcy.post(f"/supplier/{tomlinson.supplier_id}/requests/{share.id}/quote",
                   data={"quote_number": "T-1", "price_per_m3": "210.00", "short_load_charge": "75", "valid_until": delivery})
    allow_early_order(share)
    g.pop("_login_user", None)
    client.post(f"/projects/{project.id}/supplier-requests/{share.id}/approve-quote")
    client.post(f"/projects/{project.id}/supplier-requests/{share.id}/order", data={**SIGN, "site_contact": "Ben"})
    return project, share, tomlinson


def test_a_second_press_or_second_tab_orders_the_concrete_once(app, client):
    project, share, _t = _sent_and_ordered(client, app)
    again = client.post(f"/projects/{project.id}/supplier-requests/{share.id}/order", data={**SIGN, "site_contact": "Ben"},
                        follow_redirects=True)
    assert b"already placed" in again.data and SupplierPurchaseOrder.query.count() == 1


def test_a_cancelled_concrete_order_says_so_is_not_cancelled_twice_and_the_request_can_be_sent_again(app, client):
    project, share, tomlinson = _sent_and_ordered(client, app)
    order = SupplierPurchaseOrder.query.one()
    g.pop("_login_user", None)
    client.post(f"/projects/{project.id}/orders/{order.id}/cancel", data={"reason": "Wrong strength"})
    db.session.expire_all()
    assert SupplierPurchaseOrder.query.one().status == "CANCELLED"
    twice = client.post(f"/projects/{project.id}/orders/{order.id}/cancel", data={"reason": "again"}, follow_redirects=True)
    assert b"already cancelled" in twice.data
    g.pop("_login_user", None)
    retry = client.post(f"/projects/{project.id}/supplier-requests/{share.id}/order", data={**SIGN, "site_contact": "Ben"},
                        follow_redirects=True)
    assert b"was cancelled. Nothing new was ordered" in retry.data and b"withdraw this request and send it again" in retry.data
    assert SupplierPurchaseOrder.query.count() == 1
    g.pop("_login_user", None)
    client.post(f"/projects/{project.id}/supplier-requests/{share.id}/withdraw")
    db.session.expire_all()
    assert db.session.get(SupplierRequestShare, share.id).status == "WITHDRAWN"
    g.pop("_login_user", None)
    resend = client.post(f"/projects/{project.id}/concrete-requests", data={
        "volume_m3": "4.5", "strength_mpa": "35", "delivery_date": (local_today() + timedelta(days=9)).isoformat(),
        "placement": "Chute", "contractor_supplier_account_id": tomlinson.id}, follow_redirects=True)
    assert b"sent to Tomlinson" in resend.data and SupplierRequestShare.query.filter_by(status="SENT").count() == 1
