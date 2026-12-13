"""Capture the Estimator, Proposal and Cost pages (desktop, iPad, iPhone) from a synthetic database; never real data.
Usage: python3 tools/design_system/capture_modules.py <output dir>
Writes <name>_<device>.png plus overflow and small-touch-target measurements in modules.json."""
import json, sys, threading
from datetime import date
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _browser  # noqa: E402
root = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(root))
from app import create_app, db  # noqa
from app.models import Client, Project  # noqa
from app.services import create_estimate  # noqa
from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing  # noqa
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization  # noqa
from app.services.proposals import create_proposal, create_proposal_template  # noqa
from tests.auth_fixtures import ensure_office_user, DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD  # noqa
from tests.proposal_issue_support import make_issuable  # noqa

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
f = out / "modules.sqlite"; f.unlink(missing_ok=True)
app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{f}", "SECRET_KEY": "capture-only", "WTF_CSRF_ENABLED": False})
with app.app_context():
    db.create_all(); ensure_default_organization(); ensure_office_user()
    c = Client(name="Synthetic Client", organization_id=DEFAULT_ORGANIZATION_ID, email="s@example.invalid", phone="613-555-0100", address="1 Synthetic Road")
    db.session.add(c); db.session.flush()
    p = Project(name="Synthetic Oak Street", client_id=c.id, organization_id=DEFAULT_ORGANIZATION_ID, status="Estimating")
    db.session.add(p); db.session.commit(); pid = p.id
    est = create_estimate(project_id=pid, estimate_number="EST-2026-0001", title="Synthetic Estimate", organization_id=DEFAULT_ORGANIZATION_ID)
    ver = est.current_version
    sec = create_section(ver, name="General")
    for d, q, u, uc in (("Mobilization", 1, "ls", 1000), ("Framing labour", 40, "hr", 62.5), ("Lumber package", 1, "ls", 4200)):
        add_manual_line(sec, line_type="Custom", description=d, quantity=q, unit=u, unit_cost=uc, markup_percent=0)
    update_version_pricing(ver, overhead_percent=10, profit_percent=10, tax_percent=5)
    tpl = create_proposal_template(organization_id=DEFAULT_ORGANIZATION_ID, name="Synthetic Template", company_name="Brayman Construction",
                                   company_address="1 Synthetic Road", company_phone="613-555-0100", company_email="s@example.invalid",
                                   company_website="https://example.invalid", logo_path="branding/brayman-construction-logo.png",
                                   primary_color="#35383C", accent_color="#C49A42", is_default=True, is_active=True)
    make_issuable(ver)
    prop = create_proposal(estimate=est, version=ver, template=tpl, title="Synthetic Proposal", status="Draft", proposal_number=None,
                           valid_until=date(2026, 12, 31), organization_id=DEFAULT_ORGANIZATION_ID)
    eid, vid, prid = est.id, ver.id, prop.id
srv = make_server("127.0.0.1", 5097, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:5097"
PAGES = {"estimates_list": "/estimates/", "estimate_detail": f"/estimates/{eid}", "estimate_version": f"/estimates/{eid}/versions/{vid}",
         "proposals_list": "/proposals/", "proposal_detail": f"/proposals/{prid}", "project_baseline": f"/projects/{pid}/baseline",
         "approved_costs": "/estimates/approved-costs", "accounting": "/accounting/"}
SWEEP = ["/accounting", "/accounting/invoices", "/accounting/receipts", "/admin", "/assemblies/", "/clients/", "/clients/new", "/company-attention",
         "/cost-library/", "/costs-and-pricing/", "/decision-tools/", "/deliveries", "/documents", "/equipment", "/estimating/start",
         "/getting-started", "/historical-estimates/", "/labour-engine/", "/material-catalogue/", "/more", "/operations/attention",
         "/operations/deliveries", "/operations/extra-work", "/operations/job-updates", "/operations/material-requests", "/operations/reminders",
         "/pricing-engine/", "/project-controls/change-orders", "/projects/new", "/proposal-templates", "/purchasing", "/schedule", "/settings",
         "/settings/brand-profile", "/settings/crews", "/settings/hours-policy", "/settings/people", "/subcontractors", "/time", "/time-and-money",
         "/time/banked-hours", "/time/company", "/work-structure/", "/workflow", "/account/password"]
if "--sweep" in sys.argv:
    PAGES = {p.strip("/").replace("/", "_") or "root": p for p in SWEEP}
DEVICES = {"desktop": dict(viewport={"width": 1366, "height": 768}), "ipad": dict(viewport={"width": 820, "height": 1180}, has_touch=True, is_mobile=True),
           "iphone": dict(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)}
res = {}
PROBE = """() => ({status: document.title, overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  small: [...document.querySelectorAll('a,button,input,select,summary')].filter(e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && e.type !== 'hidden' && !e.closest('[hidden]') && (r.height < 44 || r.width < 44) })
    .map(e => e.tagName + (e.className ? '.' + String(e.className).split(' ')[0] : '') + ' ' + Math.round(e.getBoundingClientRect().width) + 'x' + Math.round(e.getBoundingClientRect().height))})"""
with sync_playwright() as pw:
    b = _browser.launch(pw)
    for dev, kw in DEVICES.items():
        ctx = b.new_context(device_scale_factor=2, **kw); pg = ctx.new_page()
        pg.goto(B + "/login"); pg.fill("input[name=email]", DEFAULT_OFFICE_EMAIL); pg.fill("input[name=password]", DEFAULT_OFFICE_PASSWORD)
        pg.click("button[type=submit]"); pg.wait_for_load_state("networkidle")
        for name, path in PAGES.items():
            r = pg.goto(B + path); pg.wait_for_load_state("networkidle")
            m = pg.evaluate(PROBE); m["http"] = r.status
            res[f"{dev}_{name}"] = m
            pg.screenshot(path=str(out / f"{name}_{dev}.png"), full_page=(dev != "desktop")) if "--sweep" not in sys.argv or dev != "iphone" or True else None
            sel = {"estimate_version": "[data-est-tabs] [role=tab]", "proposal_detail": "[data-prop-tabs] [role=tab]"}.get(name)
            if sel and "--sweep" not in sys.argv:
                for i in range(pg.locator(sel).count()):
                    t = pg.locator(sel).nth(i)
                    label = (t.inner_text() or str(i)).strip().split("\n")[0]
                    t.click(); pg.wait_for_timeout(250)
                    slug = "".join(ch if ch.isalnum() else "_" for ch in label.lower()).strip("_")
                    res[f"{dev}_{name}_tab_{slug}"] = pg.evaluate(PROBE) | {"http": r.status}
                    pg.screenshot(path=str(out / f"{name}_tab_{slug}_{dev}.png"), full_page=(dev != "desktop"))
        ctx.close()
    b.close()
json.dump(res, open(out / ("sweep.json" if "--sweep" in sys.argv else "modules.json"), "w"), indent=1)
for k, v in res.items():
    print(k, v["http"], "overflow", v["overflowX"], "small", len(v["small"]))
