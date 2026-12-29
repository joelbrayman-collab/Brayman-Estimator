"""Read the review state an Office quote form really carries, so tests post what the served page posts."""
from lxml import html as lxml_html


def served_basis(client, quote_id, form="accept"):
    """The hidden `basis` of the served Office form: accept | decline | sent (quote page) or edit (the change page)."""
    if form == "edit":
        page = lxml_html.fromstring(client.get(f"/service/quotes/{quote_id}/edit").data)
        return page.xpath("//form[@data-edit-quote]//input[@name='basis']")[0].get("value")
    page = lxml_html.fromstring(client.get(f"/service/quotes/{quote_id}").data)
    action = {"accept": "/accept", "decline": "/decline", "sent": "/sent"}[form]
    return page.xpath(f"//form[contains(@action,'{action}')]//input[@name='basis']")[0].get("value")


def accept(client, quote_id, who="Dr. Birch", how="Phone", **kw):
    return client.post(f"/service/quotes/{quote_id}/accept",
                       data={"accepted_by": who, "how": how, "basis": served_basis(client, quote_id, "accept")}, **kw)
