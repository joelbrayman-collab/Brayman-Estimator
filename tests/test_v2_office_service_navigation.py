"""Start service and quick quote workflows from the Office sidebar."""
from lxml import html

from tests.test_v2_field_week_from_seed import PHONE, week  # noqa: F401
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401


def test_office_service_links_and_field_separation(week):
    _, _, _, office, tech, _ = week
    home = html.fromstring(office.get("/", follow_redirects=True).data)
    for label, path in (("Service calls", "/service"), ("Quick quotes", "/service/quotes")):
        links = home.xpath('//aside[@id="shell-sidebar"]//a[normalize-space(.)=$name]/@href', name=label)
        assert links == [path]
        page = office.get(links[0])
        assert page.status_code == 200
        assert html.fromstring(page.data).xpath('//aside//a[@href="/service" and contains(@class,"is-active")]')
    field = tech.get("/field/today", headers=PHONE)
    assert field.status_code == 200
    assert not html.fromstring(field.data).xpath('//a[@href="/service" or @href="/service/quotes"]')
