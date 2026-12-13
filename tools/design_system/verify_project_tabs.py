"""Verify Project Home tabs (visibility per tab, deep link, keyboard, overflow) and capture each tab of Stage 1 pages from a synthetic in-memory database (never real data).

Usage: python3 tools/design_system/capture.py <output dir> [width height]
Renders each page twice: standard on (default) and ?ds=0 (previous look, diagnostic comparison only). Also dumps computed shell metrics.
"""
import json, sys, threading, time
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
import _browser  # noqa: E402

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
from app import create_app, db  # noqa: E402
from app.models import Client, Project  # noqa: E402
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization  # noqa: E402
from tests.auth_fixtures import ensure_office_user, DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD  # noqa: E402

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
W, H = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (1366, 768)
db_file = out / "capture.sqlite"
db_file.unlink(missing_ok=True)
app = create_app({"TESTING": False, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}", "SECRET_KEY": "capture-only",
                  "WTF_CSRF_ENABLED": False})
with app.app_context():
    db.create_all(); ensure_default_organization(); ensure_office_user()
    c = Client(name="Synthetic Client", organization_id=DEFAULT_ORGANIZATION_ID, email="s@example.invalid",
               phone="613-555-0100", address="1 Synthetic Road")
    db.session.add(c); db.session.flush()
    p = Project(name="Synthetic Oak Street", client_id=c.id, organization_id=DEFAULT_ORGANIZATION_ID, status="Estimating")
    db.session.add(p); db.session.commit(); pid = p.id
srv = make_server("127.0.0.1", 5099, app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = "http://127.0.0.1:5099"
_unused = {"home": "/", "projects": "/projects", "project_home": f"/projects/{pid}"}
metrics = {}

res = {}
with sync_playwright() as pw:
    b = _browser.launch(pw)
    for label, (w, h) in {"desktop": (W, H), "iphone": (390, 844), "ipad": (820, 1180)}.items():
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=label != "desktop")
        pg = ctx.new_page()
        pg.goto(base + "/login"); pg.fill("input[name=email]", DEFAULT_OFFICE_EMAIL); pg.fill("input[name=password]", DEFAULT_OFFICE_PASSWORD)
        pg.click("button[type=submit]"); pg.wait_for_load_state("networkidle")
        pg.goto(base + f"/projects/{pid}"); pg.wait_for_load_state("networkidle")
        r = {"tabs": pg.eval_on_selector_all("[data-hub-tabs] [role=tab]", "els => els.map(e => e.textContent.trim())")}
        for name in r["tabs"]:
            pg.get_by_role("tab", name=name, exact=True).click()
            vis = pg.evaluate("() => [...document.querySelectorAll('[data-project-sections] > details.ts-details')].filter(d => !d.hidden).map(d => d.id)")
            r[name] = {"visible_sections": vis, "overviewVisible": pg.evaluate("() => ['[data-ts-attention]','[data-project-health]','.ts-next','.project-overview-grid'].map(s => { const e=document.querySelector(s); return e ? getComputedStyle(e).display !== 'none' : null })"),
                       "overflowX": pg.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")}
            pg.screenshot(path=str(out / f"project_home_tab_{name.replace(' ', '').replace('&','and')}_{label}.png"))
        pg.goto(base + f"/projects/{pid}#ts-purchasing"); pg.wait_for_load_state("networkidle")
        r["deeplink_ts-purchasing_active"] = pg.get_attribute("[data-project-task-screen]", "data-hub-active")
        pg.goto(base + f"/projects/{pid}"); pg.wait_for_load_state("networkidle")
        pg.get_by_role("tab", name="Schedule", exact=True).focus(); pg.keyboard.press("ArrowRight")
        r["keyboard_ArrowRight_from_Schedule"] = pg.get_attribute("[data-project-task-screen]", "data-hub-active")
        pg.goto(base + f"/projects/{pid}?ds=0"); pg.wait_for_load_state("networkidle")
        r["ds0_tabs_visible"] = pg.locator("[data-hub-tabs]").is_visible()
        res[label] = r
    b.close()
json.dump(res, open(out / "project_tabs_verify.json", "w"), indent=1)
print(json.dumps(res, indent=1))
