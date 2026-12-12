"""Browser checks on a synthetic database: Back behaviour and iPhone-width overflow/touch targets.
Usage: python3 tools/design_system/verify_back_and_mobile.py <output dir>"""
import json, sys, threading
from pathlib import Path
from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
import _browser  # noqa: E402
root = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(root))
from app import create_app, db  # noqa
from app.models import Client, Project  # noqa
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization  # noqa
from tests.auth_fixtures import ensure_office_user, DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD  # noqa
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
f = out / "verify.sqlite"; f.unlink(missing_ok=True)
app = create_app({"SQLALCHEMY_DATABASE_URI": f"sqlite:///{f}", "SECRET_KEY": "verify-only", "WTF_CSRF_ENABLED": False})
with app.app_context():
    db.create_all(); ensure_default_organization(); ensure_office_user()
    c = Client(name="Synthetic Client", organization_id=DEFAULT_ORGANIZATION_ID, email="s@example.invalid", phone="613-555-0100", address="1 Synthetic Road")
    db.session.add(c); db.session.flush()
    p = Project(name="Synthetic Oak Street", client_id=c.id, organization_id=DEFAULT_ORGANIZATION_ID, status="Estimating")
    db.session.add(p); db.session.commit(); pid = p.id
srv = make_server("127.0.0.1", 5098, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = "http://127.0.0.1:5098"; res = {}
def login(pg):
    pg.goto(B + "/login"); pg.fill("input[name=email]", DEFAULT_OFFICE_EMAIL); pg.fill("input[name=password]", DEFAULT_OFFICE_PASSWORD)
    pg.click("button[type=submit]"); pg.wait_for_load_state("networkidle")
with sync_playwright() as pw:
    br = _browser.launch(pw)
    ctx = br.new_context(viewport={"width": 1366, "height": 768}); pg = ctx.new_page(); login(pg)
    # 1 history back
    pg.goto(B + "/projects"); pg.goto(B + f"/projects/{pid}")
    res["back_visible_after_history"] = pg.is_visible("#header-back-btn")
    pg.click("#header-back-btn"); pg.wait_for_load_state("networkidle"); res["back_returns_to_projects"] = pg.url.rstrip("/").endswith("/projects")
    # 2 logical parent with no history (deep link in a fresh tab)
    p2 = ctx.new_page(); p2.goto(B + f"/projects/{pid}"); p2.wait_for_load_state("networkidle")
    res["deep_link_back_visible"] = p2.is_visible("#header-back-btn"); res["deep_link_parent"] = p2.get_attribute("#header-back-btn", "href")
    # 3 scroll restoration
    p2.goto(B + f"/projects/{pid}"); p2.evaluate("window.scrollTo(0, 500)"); p2.wait_for_timeout(200)
    y1 = p2.evaluate("window.scrollY")
    p2.goto(B + "/projects"); p2.go_back(); p2.wait_for_load_state("load"); p2.wait_for_timeout(500)
    res["scroll_before_after"] = [y1, p2.evaluate("window.scrollY")]
    # 4 dirty form guard: any POST form with an input
    p2.goto(B + f"/projects/{pid}"); sel = "form[method=post] input[type=text], form[method=post] input:not([type])"
    p2.evaluate("document.querySelectorAll('details').forEach(d=>d.open=true)")
    vis = p2.locator(sel + ":visible")
    if vis.count():
        vis.first.fill("x"); msgs = []; p2.on("dialog", lambda d: (msgs.append(d.message), d.dismiss()))
        p2.click("a.sidebar-link >> nth=0"); p2.wait_for_timeout(300); res["dirty_prompted_once_and_stayed"] = (len(msgs) == 1, f"/projects/{pid}" in p2.url)
    else: res["dirty_form_found"] = False
    # 5 iPhone viewports
    for name, (w, h) in {"iphone_se": (375, 667), "iphone_std": (390, 844), "iphone_max": (430, 932)}.items():
        mc = br.new_context(viewport={"width": w, "height": h}, device_scale_factor=3, is_mobile=True, has_touch=True); mp = mc.new_page(); login(mp)
        for pn, path in {"home": "/", "projects": "/projects", "project_home": f"/projects/{pid}"}.items():
            mp.goto(B + path); mp.wait_for_load_state("networkidle")
            m = mp.evaluate("""() => { const small=[...document.querySelectorAll('a,button,input,select,summary')].filter(e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&s.visibility!=='hidden'&&e.type!=='hidden'&&!e.closest('[hidden]')&&(r.height<42.5||r.width<42.5)&&!e.classList.contains("ds-back")&&e.type!=="checkbox"&&e.type!=="radio"}).slice(0,8).map(e=>e.tagName+'.'+(e.className||'').toString().slice(0,30)+' '+Math.round(e.getBoundingClientRect().width)+'x'+Math.round(e.getBoundingClientRect().height));
              return {overflowX: document.documentElement.scrollWidth-document.documentElement.clientWidth, smallTargets: small}}""")
            res[f"{name}_{pn}"] = m; mp.screenshot(path=str(out / f"{name}_{pn}.png"))
        mc.close()
    br.close()
json.dump(res, open(out / "verify.json", "w"), indent=1); print(json.dumps(res, indent=1))
