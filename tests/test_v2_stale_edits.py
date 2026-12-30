"""V2-006 stale edits from two open tabs, on synthetic rendered forms: neither tab silently undoes the other's change, a clash on the
same field is refused in words, and a retry of a saved form changes nothing more. Synthetic only."""
from __future__ import annotations

from lxml import html as lxml_html

from app import db
from app.models import Client
from tests.test_v2_field_week_from_seed import week  # noqa: F401


def _tab(office, url, form_xpath):
    r = office.get(url)
    assert r.status_code == 200, (url, r.status_code)
    form = lxml_html.fromstring(r.data).xpath(form_xpath)[0]
    data = {}
    for i in form.xpath(".//input[@name] | .//textarea[@name] | .//select[@name]"):
        if i.tag == "select":
            opt = i.xpath("./option[@selected]") or i.xpath("./option[1]")
            data[i.get("name")] = opt[0].get("value", opt[0].text_content()) if opt else ""
        elif i.tag == "textarea":
            data[i.get("name")] = i.text_content()
        elif i.get("type") in ("checkbox", "radio") and i.get("checked") is None:
            continue
        else:
            data[i.get("name")] = i.get("value") or ""
    return form.get("action") or url, data


def _client_id(week):
    seed, out, app, office, tech, public = week
    return out["bakery_id"] if "bakery_id" in out else Client.query.filter_by(name="Synthetic Bakery").one().id


def test_two_tabs_on_one_client_each_keep_their_own_change(week):
    office = week[3]
    cid = _client_id(week)
    url = f"/clients/{cid}"
    a_action, a = _tab(office, url, "//form[@data-customer-form]")
    b_action, b = _tab(office, url, "//form[@data-customer-form]")
    assert office.post(a_action, data={**a, "phone": "613-555-0111"}).status_code == 302
    r = office.post(b_action, data={**b, "company": "Bakery Holdings (synthetic)"})  # tab B never touched the phone
    assert r.status_code in (200, 302)
    db.session.expire_all()
    c = db.session.get(Client, cid)
    assert c.phone == "613-555-0111", "tab B's save silently put the old phone number back"
    assert c.company == "Bakery Holdings (synthetic)"


def test_a_clash_on_the_same_field_is_refused_in_words_and_a_saved_form_sent_again_changes_nothing_more(week):
    office = week[3]
    cid = _client_id(week)
    url = f"/clients/{cid}"
    a_action, a = _tab(office, url, "//form[@data-customer-form]")
    b_action, b = _tab(office, url, "//form[@data-customer-form]")
    assert office.post(a_action, data={**a, "phone": "613-555-0111"}).status_code == 302
    assert office.post(a_action, data={**a, "phone": "613-555-0111"}).status_code == 302  # a lost response, sent again
    r = office.post(b_action, data={**b, "phone": "613-555-0222"})  # tab B changes the same field to something else
    assert r.status_code == 409 and b"613-555-0111" in r.data and b"nothing was saved" in r.data
    db.session.expire_all()
    assert db.session.get(Client, cid).phone == "613-555-0111"
    # the page shown after the clash carries the current basis: the person's second try goes through
    c_action, c = _tab(office, url, "//form[@data-customer-form]")
    assert office.post(c_action, data={**c, "phone": "613-555-0222"}).status_code == 302
    db.session.expire_all()
    assert db.session.get(Client, cid).phone == "613-555-0222"


def test_four_tabs_saving_different_fields_at_once_keep_every_change(week):
    from tests.test_v2_field_week_from_seed import _login
    from tests.test_v2_quote_customer_answer import _race
    seed, out, app, office, tech, public = week
    cid = _client_id(week)
    url = f"/clients/{cid}"
    clients, forms = [], []
    for _ in range(4):
        c = app.test_client()
        _login(c, app, seed.OFFICE[0])
        clients.append(c)
        forms.append(_tab(c, url, "//form[@data-customer-form]"))
    changes = [{"phone": "613-555-0101"}, {"company": "Bakery Holdings (synthetic)"}, {"city": "Kanata"}, {"notes": "Back door code is synthetic"}]
    _race([lambda c=c, f=f, ch=ch: c.post(f[0], data={**f[1], **ch}) for c, f, ch in zip(clients, forms, changes)])
    db.session.expire_all()
    c = db.session.get(Client, cid)
    assert (c.phone, c.company, c.city, c.notes) == ("613-555-0101", "Bakery Holdings (synthetic)", "Kanata", "Back door code is synthetic")


def test_an_old_page_without_a_basis_still_saves_as_before(week):
    office = week[3]
    cid = _client_id(week)
    action, data = _tab(office, f"/clients/{cid}", "//form[@data-customer-form]")
    data.pop("form_basis")
    assert office.post(action, data={**data, "phone": "613-555-0333"}).status_code == 302
    db.session.expire_all()
    assert db.session.get(Client, cid).phone == "613-555-0333"


def _item(week, start, end):
    from app.models.work_structure import ProjectWorkElement
    from app.models.project import Project
    from app.services.schedule import create_schedule_item
    seed, out, app, office, tech, public = week
    pid = out["gc_project_id"]
    org = db.session.get(Project, pid).organization_id
    element = ProjectWorkElement(organization_id=org, project_id=pid, display_name="Finish carpentry", sort_order=1, status="ACTIVE")
    db.session.add(element)
    db.session.flush()
    item = create_schedule_item(project_id=pid, project_work_element_id=element.id, scheduled_start=start, scheduled_end=end, organization_id=org)
    db.session.commit()
    return item.id


def test_two_tabs_on_one_schedule_item_each_keep_their_own_date_and_a_clash_is_refused(week):
    from datetime import date
    from app.models.schedule import WorkScheduleItem
    office = week[3]
    iid = _item(week, date(2099, 3, 15), date(2099, 3, 19))
    url = f"/schedule/items/{iid}"
    xp = "//form[.//input[@name='scheduled_start']]"
    a_action, a = _tab(office, url, xp)
    b_action, b = _tab(office, url, xp)
    assert office.post(a_action, data={**a, "scheduled_end": "2099-03-22"}).status_code == 302
    assert office.post(a_action, data={**a, "scheduled_end": "2099-03-22"}).status_code == 302  # lost response, sent again
    assert office.post(b_action, data={**b, "scheduled_start": "2099-03-16"}).status_code == 302  # B never touched the end
    db.session.expire_all()
    row = db.session.get(WorkScheduleItem, iid)
    assert (row.scheduled_start, row.scheduled_end) == (date(2099, 3, 16), date(2099, 3, 22)), "a tab put the other tab's date back"
    # the same date changed two ways: refused in words, nothing changes
    c_action, c = _tab(office, url, xp)
    d_action, d = _tab(office, url, xp)
    assert office.post(c_action, data={**c, "scheduled_end": "2099-03-25"}).status_code == 302
    r = office.post(d_action, data={**d, "scheduled_end": "2099-03-30"})
    assert r.status_code == 409 and b"nothing was saved" in r.data and b"2099-03-25" in r.data
    db.session.expire_all()
    assert db.session.get(WorkScheduleItem, iid).scheduled_end == date(2099, 3, 25)


def _location(pid):
    from app.models.project import Project
    db.session.expire_all()
    loc = db.session.get(Project, pid).location
    return (loc.street, loc.municipality, loc.province_state, loc.postal_zip, loc.country) if loc else None


def test_two_tabs_on_the_project_location_each_keep_their_own_field_and_a_clash_is_refused(week):
    office = week[3]
    pid = week[1]["gc_project_id"]
    url = f"/projects/{pid}/location/edit"
    xp = "//form[.//input[@name='street']]"
    base_a = _tab(office, url, xp)
    assert office.post(base_a[0], data={**base_a[1], "street": "1 Synthetic Lane", "municipality": "Ottawa", "province_state": "ON", "postal_zip": "K1A 0B1", "country": "Canada"}).status_code == 302
    a_action, a = _tab(office, url, xp)
    b_action, b = _tab(office, url, xp)
    assert office.post(a_action, data={**a, "street": "2 Synthetic Lane"}).status_code == 302
    assert office.post(a_action, data={**a, "street": "2 Synthetic Lane"}).status_code == 302  # lost response, sent again
    assert office.post(b_action, data={**b, "postal_zip": "K1A 0B2"}).status_code == 302  # B never touched the street
    assert _location(pid) == ("2 Synthetic Lane", "Ottawa", "ON", "K1A 0B2", "Canada"), _location(pid)
    c_action, c = _tab(office, url, xp)
    d_action, d = _tab(office, url, xp)
    assert office.post(c_action, data={**c, "street": "3 Synthetic Lane"}).status_code == 302
    r = office.post(d_action, data={**d, "street": "9 Other Road", "municipality": "New <Town>"})
    page = lxml_html.fromstring(r.data)
    notice = page.xpath("//*[@data-unsaved-edits]")[0]
    assert "9 Other Road" in notice.text_content() and "New <Town>" in notice.text_content()
    assert not notice.xpath(".//town") and not notice.xpath(".//input")
    assert page.xpath("//input[@name='street']/@value") == ["3 Synthetic Lane"]
    assert r.status_code == 409 and b"nothing was saved" in r.data and b"3 Synthetic Lane" in r.data
    assert _location(pid)[0] == "3 Synthetic Lane"


def test_a_refused_location_save_keeps_what_the_person_typed_and_the_retry_saves(week):
    office = week[3]
    pid = week[1]["gc_project_id"]
    url = f"/projects/{pid}/location/edit"
    xp = "//form[.//input[@name='street']]"
    action, form = _tab(office, url, xp)
    r = office.post(action, data={**form, "street": "7 Typed Street", "municipality": "Nepean", "permit_context_class": "NOT-A-CLASS"})
    assert r.status_code in (200, 400) and b"Invalid permit context class" in r.data
    page = lxml_html.fromstring(r.data)
    assert page.xpath("//input[@name='street']/@value") == ["7 Typed Street"], "what the person typed was thrown away"
    action2 = page.xpath(xp)[0]
    retry = {i.get("name"): i.get("value") or "" for i in action2.xpath(".//input[@name]")}
    retry["permit_context_class"] = form["permit_context_class"]
    assert office.post(action2.get("action") or url, data=retry).status_code == 302
    assert _location(pid)[:2] == ("7 Typed Street", "Nepean")


def _versions(pid):
    from app.models.project import Project
    db.session.expire_all()
    rows = sorted(db.session.get(Project, pid).commercial_contexts, key=lambda c: c.version_number)
    return rows


def _ctx_form(office, pid):
    return _tab(office, f"/projects/{pid}/commercial-context/edit", "//form[.//select[@name='project_type']]")


def _alt(office, pid, name):
    """A value of that select which is not the one on the page now."""
    r = office.get(f"/projects/{pid}/commercial-context/edit")
    opts = lxml_html.fromstring(r.data).xpath(f"//select[@name='{name}']/option/@value")
    current = lxml_html.fromstring(r.data).xpath(f"//select[@name='{name}']/option[@selected]/@value")
    pick = [o for o in opts if o and o not in current]
    assert pick, (name, opts, current, r.status_code)
    return pick[0]


def test_commercial_context_two_tabs_double_press_and_concurrent_saves_keep_one_clean_history(week):
    office = week[3]
    pid = week[1]["gc_project_id"]
    a_action, a = _ctx_form(office, pid)
    b_action, b = _ctx_form(office, pid)
    risk = _alt(office, pid, "execution_risk")
    stage = _alt(office, pid, "estimate_stage")
    assert office.post(a_action, data={**a, "execution_risk": risk, "change_summary": "Risk raised"}).status_code == 302
    office.post(a_action, data={**a, "execution_risk": risk, "change_summary": "Risk raised"})  # lost response, sent again
    versions = _versions(pid)
    assert [c.version_number for c in versions] == list(range(1, len(versions) + 1)) and sum(1 for c in versions if c.is_current) == 1
    n_after_a = len(versions)
    assert office.post(b_action, data={**b, "estimate_stage": stage, "change_summary": "Stage moved"}).status_code == 302
    cur = [c for c in _versions(pid) if c.is_current][0]
    assert cur.execution_risk == risk and cur.estimate_stage == stage, "tab B put tab A's risk back"
    # a double press of A's form (same data as the current version) did not add a version
    assert n_after_a == len([c for c in versions]) and len(_versions(pid)) == n_after_a + 1


def test_commercial_context_form_preselects_one_default_per_field_and_a_clash_or_a_double_press_adds_no_version(week):
    office = week[3]
    pid = week[1]["gc_project_id"]
    page = lxml_html.fromstring(office.get(f"/projects/{pid}/commercial-context/edit").data)
    for name in ("project_type", "pricing_posture", "execution_risk", "schedule_condition", "site_condition", "estimate_stage", "delivery_model"):
        chosen = page.xpath(f"//select[@name='{name}']/option[@selected]/@value")
        assert len(chosen) == 1, (name, chosen)  # not every option marked, which a browser reads as the last one
    assert page.xpath("//select[@name='execution_risk']/option[@selected]/@value") == ["Normal"]
    a_action, a = _ctx_form(office, pid)
    b_action, b = _ctx_form(office, pid)
    risk = _alt(office, pid, "execution_risk")
    assert office.post(a_action, data={**a, "execution_risk": risk}).status_code == 302
    n = len(_versions(pid))
    r = office.post(a_action, data={**a, "execution_risk": risk}, follow_redirects=True)  # the same page, sent again
    assert len(_versions(pid)) == n and b"already saved" in r.data
    r = office.post(b_action, data={**b, "execution_risk": "Low" if risk != "Low" else "Elevated",
                                    "change_summary": "Keep this note"})
    assert b"Keep this note" in r.data and b"data-unsaved-edits" in r.data  # B changes the field A already changed
    assert r.status_code == 409 and b"nothing was saved" in r.data and len(_versions(pid)) == n
    assert [c.version_number for c in _versions(pid)] == list(range(1, n + 1))  # older versions are untouched


def test_four_sessions_saving_the_decision_context_at_once_number_the_versions_one_after_another(week):
    from tests.test_v2_field_week_from_seed import _login
    from tests.test_v2_quote_customer_answer import _race
    seed, out, app, office, tech, public = week
    pid = out["gc_project_id"]
    clients, forms = [], []
    for _ in range(4):
        c = app.test_client()
        _login(c, app, seed.OFFICE[0])
        clients.append(c)
        forms.append(_tab(c, f"/projects/{pid}/commercial-context/edit", "//form[.//select[@name='project_type']]"))
    changes = [{"execution_risk": "Low"}, {"estimate_stage": _alt(office, pid, "estimate_stage")}, {"site_condition": _alt(office, pid, "site_condition")},
               {"schedule_condition": _alt(office, pid, "schedule_condition")}]
    _race([lambda c=c, f=f, ch=ch: c.post(f[0], data={**f[1], **ch}) for c, f, ch in zip(clients, forms, changes)])
    versions = _versions(pid)
    assert [c.version_number for c in versions] == list(range(1, len(versions) + 1)), [c.version_number for c in versions]
    assert sum(1 for c in versions if c.is_current) == 1
    cur = [c for c in versions if c.is_current][0]
    assert cur.execution_risk == "Low" and cur.estimate_stage == changes[1]["estimate_stage"] and cur.site_condition == changes[2]["site_condition"] \
        and cur.schedule_condition == changes[3]["schedule_condition"], "a concurrent save put another tab's change back"


def test_high_risk_reason_retry_keeps_draft_and_saves_once(week):
    office = week[3]
    pid = week[1]["gc_project_id"]
    action, data = _ctx_form(office, pid)
    before = len(_versions(pid))
    rejected = office.post(action, data={**data, "execution_risk": "High", "justification_reason": "",
                                          "change_summary": "New site constraints"})
    doc = lxml_html.fromstring(rejected.data)
    assert b"Your company requires a reason for these settings. Enter a reason and save again." in rejected.data
    assert doc.xpath("//select[@name='execution_risk']/option[@selected]/@value") == ["High"]
    assert doc.xpath("//input[@name='change_summary']/@value") == ["New site constraints"]
    assert len(_versions(pid)) == before
    retry = {**data, "execution_risk": "High", "change_summary": "New site constraints",
             "justification_reason": "Limited site access"}
    for _ in range(2):
        assert office.post(action, data=retry).status_code == 302
    versions = _versions(pid)
    assert len(versions) == before + 1
    assert versions[-1].execution_risk == "High"
