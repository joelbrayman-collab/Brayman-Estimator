from decimal import Decimal
from lxml import html
from app import db
from app.models.cost_item import CostItem
from app.services.cost_categories import COST_ITEM_CATEGORIES
from app.services.trade_pricebooks import STARTER, install
from tests.test_change_order_review_workflow import app
from tests.test_v2_005_second_company_roles import world, _client_for, _fresh

def test_starter_categories():
    assert {r[2] for items in STARTER.values() for r in items} <= set(COST_ITEM_CATEGORIES)

def test_edit_service(app,world):
    assert app.testing and app.config['SQLALCHEMY_DATABASE_URI']=='sqlite:///:memory:'
    org=world['org']
    install(org,'electrical')
    client=_client_for(app,world['admin'])
    item=CostItem.query.filter_by(code='EL-GFCI',organization_id=org).one()
    path=f'/cost-library/{item.id}/edit'
    app.config.update(WTF_CSRF_ENABLED=True)
    _fresh()
    form=html.fromstring(client.get(path).data).xpath('//form[.//input[@name="unit_cost"]]')[0]
    assert form.xpath('.//option[@selected and @value="Service"]')
    data=dict(form.form_values())
    data["csrf_token"],=form.xpath("//meta[@name='csrf-token']/@content")
    data['unit_cost']='88.88'
    _fresh()
    assert client.post(path,data=data).status_code==302
    _fresh()
    assert CostItem.query.filter_by(code='EL-GFCI',organization_id=org).one().unit_cost==Decimal('88.88')
    assert html.fromstring(client.get(path).data).xpath('//input[@name="unit_cost"]/@value')==['88.88']
