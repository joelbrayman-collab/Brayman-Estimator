"""Capture Cost Control (the Costs tab of Project Home) for an authorized and an unauthorized synthetic user, on desktop, iPad
and iPhone; never real data. Authorized = an office user holding the existing PROJECT_PERFORMANCE grant (the Practice person
"Cora Costs (training)" is set up the same way). Unauthorized = the same office user without the grant.
Usage: python3 tools/design_system/capture_cost_control.py <output dir>
Writes cost_<state>_<device>.png and cost_control.json (tab present?, HTTP status of the baseline page, overflow, small targets)."""
import json, sys, threading
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _browser  # noqa: E402
root = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(root))
from app import create_app, db  # noqa
from app.models import Client, Project, User, UserMembership  # noqa
from app.services.access_domains import ACCESS_DOMAIN_PROJECT_PERFORMANCE, grant_access_domain, revoke_access_domain  # noqa
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization  # noqa
from tests.auth_fixtures import ensure_office_user, DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD  # noqa

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
f = out / "cost_control.sqlite"; f.unlink(missing_ok=True)
app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{f}", "SECRET_KEY": "capture-only", "WTF_CSRF_ENABLED": False})
with app.app_context():
    db.create_all(); ensure_default_organization(); ensure_office_user()
    c = Client(name="Synthetic Client", organization_id=DEFAULT_ORGANIZATION_ID, email="s@example.invalid", phone="613-555-0100", address="1 Synthetic Road")
    db.session.add(c); db.session.flush()
    p = Project(name="Synthetic Oak Street", client_id=c.id, organization_id=DEFAULT_ORGANIZATION_ID, status="Active")
    db.session.add(p); db.session.commit(); pid = p.id
    user = User.query.filter_by(email=DEFAULT_OFFICE_EMAIL).one()
    mid = UserMembership.query.filter_by(user_id=user.id, organization_id=DEFAULT_ORGANIZATION_ID).one().id
srv = make_server("127.0.0.1", 5096, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:5096"
DEVICES = {"desktop": (1366, 768, False), "ipad": (820, 1180, True), "iphone": (390, 844, True)}
SMALL = """() => [...document.querySelectorAll('a,button,input:not([type=hidden]),select,summary,[role=tab]')].filter(e => {
  const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
  return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && (r.height < 43.5 || r.width < 43.5) && !['checkbox','radio'].includes(e.type);
}).slice(0, 12).map(e => e.tagName + (e.className ? '.' + String(e.className).split(' ')[0] : '') + ' ' + Math.round(e.getBoundingClientRect().width) + 'x' + Math.round(e.getBoundingClientRect().height))"""
report = {}
with sync_playwright() as pw:
    browser = _browser.launch(pw)
    with app.app_context():
        grant_access_domain(membership_id=mid, domain_key=ACCESS_DOMAIN_PROJECT_PERFORMANCE)
    seed = browser.new_context(viewport={"width": 1366, "height": 768}).new_page()
    seed.goto(B + "/login"); seed.fill("#email", DEFAULT_OFFICE_EMAIL); seed.fill("#password", DEFAULT_OFFICE_PASSWORD)
    seed.click("button:has-text('Sign in')"); seed.wait_for_load_state()
    for amount in ("1250.00", "480.50", "3200.00"):  # synthetic actual direct costs, one per class in turn
        seed.goto(f"{B}/projects/{pid}"); seed.get_by_role("tab", name="Costs").click()
        seed.locator(".cc-tabs [role=tab]", has_text="Actual Costs").click()
        sel = seed.locator("form[action*='direct-cost'] select[name=cost_class], select[name=cost_class]").first
        opts = sel.locator("option").all_text_contents()
        sel.select_option(index=1 + ("1250.00", "480.50", "3200.00").index(amount) % max(1, len(opts) - 1))
        seed.fill("input[name=amount]", amount); seed.fill("input[name=incurred_on]", "2026-12-10"); seed.fill("textarea[name=note]", "Synthetic capture entry")
        seed.locator("button[type=submit]:has-text('Save actual')").first.click(); seed.wait_for_load_state()
    for state in ("authorized", "unauthorized"):
        with app.app_context():
            (grant_access_domain if state == "authorized" else revoke_access_domain)(membership_id=mid, domain_key=ACCESS_DOMAIN_PROJECT_PERFORMANCE)
        for dev, (w, h, touch) in DEVICES.items():
            ctx = browser.new_context(viewport={"width": w, "height": h}, has_touch=touch, is_mobile=(dev == "iphone"))
            pg = ctx.new_page()
            pg.goto(B + "/login"); pg.fill("#email", DEFAULT_OFFICE_EMAIL); pg.fill("#password", DEFAULT_OFFICE_PASSWORD)
            pg.click("button:has-text('Sign in')"); pg.wait_for_load_state()
            pg.goto(f"{B}/projects/{pid}"); pg.wait_for_load_state()
            has_tab = pg.get_by_role("tab", name="Costs").count() > 0
            row = {"costs_tab_present": has_tab}
            if has_tab:
                pg.get_by_role("tab", name="Costs").click()
                pg.screenshot(path=str(out / f"cost_{state}_{dev}.png"), full_page=True)
                tabs = pg.locator(".cc-tabs [role=tab]")
                row["cost_subtabs"] = [tabs.nth(i).inner_text() for i in range(tabs.count())]
                if tabs.count() > 1:
                    tabs.nth(tabs.count() - 1).click()
                    pg.screenshot(path=str(out / f"cost_{state}_{dev}_second_tab.png"), full_page=True)
                row["small_targets"] = pg.evaluate(SMALL) if touch else "n/a (mouse)"
            else:
                pg.screenshot(path=str(out / f"cost_{state}_{dev}.png"), full_page=True)
            row["overflowX"] = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
            resp = pg.goto(f"{B}/projects/{pid}/baseline")
            row["baseline_page_http"] = resp.status if resp else None
            report[f"{state}_{dev}"] = row
            ctx.close()
    browser.close()
(out / "cost_control.json").write_text(json.dumps(report, indent=1))
print(json.dumps(report, indent=1))
