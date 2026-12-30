"""Synthetic company identity in the document finder."""
from html.parser import HTMLParser

import pytest

from tests.test_v2_005_second_company_roles import app, world, _client_for, _fresh


class FinderHeading(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.text = ""

    def handle_starttag(self, tag, attrs):
        if tag == "h2" and "docs-context-name" in dict(attrs).get("class", "").split():
            self.active = True

    def handle_endtag(self, tag):
        if tag == "h2":
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.text += data


@pytest.mark.no_office_auth
def test_finder_identifies_the_signed_in_company(app, world):
    client = _client_for(app, world["admin"])
    _fresh()
    response = client.get("/documents")
    assert response.status_code == 200
    heading = FinderHeading()
    heading.feed(response.get_data(as_text=True))
    assert "Harbour Electric" in heading.text
    assert "Brayman" not in heading.text
