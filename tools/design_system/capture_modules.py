#!/usr/bin/env python3
"""Capture estimator/proposal/cost modules or Stage 1 office sweep (desktop, iPad, iPhone).

Synthetic database only. Chromium via tools/design_system/_browser.py.

Usage:
  python3 tools/design_system/capture_modules.py <output_dir>
  python3 tools/design_system/capture_modules.py <output_dir> --sweep
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _browser  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app import create_app, db  # noqa: E402

SWEEP = [
    "/accounting",
    "/accounting/invoices",
    "/accounting/receipts",
    "/admin",
    "/assemblies/",
    "/clients/",
    "/clients/new",
    "/company-attention",
    "/cost-library/",
    "/costs-and-pricing/",
    "/decision-tools/",
    "/deliveries",
    "/documents",
    "/equipment",
    "/estimating/start",
    "/getting-started",
    "/historical-estimates/",
    "/labour-engine/",
    "/material-catalogue/",
    "/more",
    "/operations/attention",
    "/operations/deliveries",
    "/operations/extra-work",
    "/operations/job-updates",
    "/operations/material-requests",
    "/operations/reminders",
    "/pricing-engine/",
    "/project-controls/change-orders",
    "/projects/new",
    "/proposal-templates",
    "/purchasing",
    "/schedule",
    "/settings",
    "/settings/brand-profile",
    "/settings/crews",
    "/settings/hours-policy",
    "/settings/people",
    "/subcontractors",
    "/time",
    "/time-and-money",
    "/time/banked-hours",
    "/time/company",
    "/work-structure/",
    "/workflow",
    "/account/password",
]
DEVICES = {
    "desktop": dict(viewport={"width": 1366, "height": 768}),
    "ipad": dict(viewport={"width": 820, "height": 1180}, has_touch=True, is_mobile=True),
    "iphone": dict(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True),
}
PROBE = """() => ({status: document.title, overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  small: [...document.querySelectorAll('a,button,input,select,summary')].filter(e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && e.type !== 'hidden' && !e.closest('[hidden]') && (r.height < 44 || r.width < 44) })
    .map(e => e.tagName + (e.className ? '.' + String(e.className).split(' ')[0] : '') + ' ' + Math.round(e.getBoundingClientRect().width) + 'x' + Math.round(e.getBoundingClientRect().height))})"""


def main() -> int:
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    sweep = "--sweep" in sys.argv
    db_file = out / ("sweep.sqlite" if sweep else "modules.sqlite")
    db_file.unlink(missing_ok=True)
    app = create_app(
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}",
            "SECRET_KEY": "capture-only",
            "WTF_CSRF_ENABLED": False,
        }
    )
    ids: dict = {}
    with app.app_context():
        from app.services.access_domains import ACCESS_DOMAIN_PROJECT_PERFORMANCE, grant_access_domain  # noqa: E402
        from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization  # noqa: E402
        from app.models import User, UserMembership  # noqa: E402
        from tests.auth_fixtures import DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD, ensure_office_user  # noqa: E402
        from synthetic_ds_seed import seed_reference_six_capture  # noqa: E402

        db.create_all()
        ensure_default_organization()
        ensure_office_user()
        user = User.query.filter_by(email=DEFAULT_OFFICE_EMAIL).one()
        mid = UserMembership.query.filter_by(user_id=user.id, organization_id=DEFAULT_ORGANIZATION_ID).one().id
        grant_access_domain(membership_id=mid, domain_key=ACCESS_DOMAIN_PROJECT_PERFORMANCE)
        ids = seed_reference_six_capture()

    pid, eid, vid, prid = ids["project_id"], ids["estimate_id"], ids["version_id"], ids["proposal_id"]
    if sweep:
        pages = {p.strip("/").replace("/", "_") or "root": p for p in SWEEP}
    else:
        pages = {
            "estimates_list": "/estimates/",
            "estimate_detail": f"/estimates/{eid}",
            "estimate_version": f"/estimates/{eid}/versions/{vid}",
            "proposals_list": "/proposals/",
            "proposal_detail": f"/proposals/{prid}",
            "project_baseline": f"/projects/{pid}/baseline",
            "approved_costs": "/estimates/approved-costs",
            "accounting": "/accounting/",
        }

    srv = make_server("127.0.0.1", 5097, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:5097"
    res: dict = {}

    with sync_playwright() as pw:
        browser = _browser.launch(pw)
        for dev, kw in DEVICES.items():
            ctx = browser.new_context(device_scale_factor=2, **kw)
            pg = ctx.new_page()
            pg.goto(base + "/login")
            pg.fill("input[name=email]", DEFAULT_OFFICE_EMAIL)
            pg.fill("input[name=password]", DEFAULT_OFFICE_PASSWORD)
            pg.click("button[type=submit]")
            pg.wait_for_load_state("networkidle")
            for name, path in pages.items():
                response = pg.goto(base + path)
                pg.wait_for_load_state("networkidle")
                m = pg.evaluate(PROBE)
                m["http"] = response.status if response else 0
                res[f"{dev}_{name}"] = m
                pg.screenshot(path=str(out / f"{name}_{dev}.png"), full_page=(dev != "desktop"))
                if not sweep:
                    sel = {"estimate_version": "[data-est-tabs] [role=tab]", "proposal_detail": "[data-prop-tabs] [role=tab]"}.get(name)
                    if sel:
                        for i in range(pg.locator(sel).count()):
                            tab = pg.locator(sel).nth(i)
                            label = (tab.inner_text() or str(i)).strip().split("\n")[0]
                            tab.click()
                            pg.wait_for_timeout(250)
                            slug = "".join(ch if ch.isalnum() else "_" for ch in label.lower()).strip("_")
                            res[f"{dev}_{name}_tab_{slug}"] = pg.evaluate(PROBE) | {"http": m["http"]}
                            pg.screenshot(path=str(out / f"{name}_tab_{slug}_{dev}.png"), full_page=(dev != "desktop"))
            ctx.close()
        browser.close()

    meta_name = "sweep.json" if sweep else "modules.json"
    (out / meta_name).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    if sweep:
        accept = ROOT / "docs/ux/design-standard-v1/acceptance/stage1-sweep-captures-20261213"
        accept.mkdir(parents=True, exist_ok=True)
        for png in out.glob("*.png"):
            (accept / png.name).write_bytes(png.read_bytes())
        (accept / meta_name).write_text((out / meta_name).read_text(encoding="utf-8"), encoding="utf-8")
        report = ROOT / "docs/ux/design-standard-v1/acceptance/stage1-sweep-report-20261213.html"
        builder = Path(__file__).resolve().parent / "build_stage1_sweep_report.py"
        subprocess.run(
            [sys.executable, str(builder), "--capture-dir", str(accept), "--out", str(report), "--device", "desktop"],
            check=True,
        )
    for k, v in res.items():
        print(k, v["http"], "overflow", v["overflowX"], "small", len(v["small"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())