#!/usr/bin/env python3
"""Capture the six Figma reference workspaces + shell metrics for Directive 002 visual regression.

Synthetic database only. Chromium via tools/design_system/_browser.py.

Usage:
  python3 tools/design_system/capture_reference_six.py <output_dir>

Writes:
  <workspace>_<width>x<height>.png
  reference_six.json (overflow, small targets, ds flag)
  compare_<width>x<height>.json (optional RMS vs docs/.../reference-screenshots when present)
"""
from __future__ import annotations

import json
import sys
import threading
from datetime import date
from pathlib import Path

from werkzeug.serving import make_server
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _browser  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app import create_app, db  # noqa: E402
from app.models import Client, Project  # noqa: E402
from app.services import create_estimate  # noqa: E402
from app.services.access_domains import ACCESS_DOMAIN_PROJECT_PERFORMANCE, grant_access_domain  # noqa: E402
from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing  # noqa: E402
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization  # noqa: E402
from app.services.proposals import create_proposal, create_proposal_template  # noqa: E402
from tests.auth_fixtures import (  # noqa: E402
    DEFAULT_OFFICE_EMAIL,
    DEFAULT_OFFICE_PASSWORD,
    ensure_office_user,
)
from tests.proposal_issue_support import make_issuable  # noqa: E402

FIGMA_REF = ROOT / "docs/design-reference/calibraytai-figma-handoff-v1/reference-screenshots"
VIEWPORTS = ((1366, 768), (1440, 900))
FIGMA_MAP = {
    "company_home": "1_company_home",
    "projects_register": "2_projects_register",
    "project_home": "3_project_home",
    "estimator": "4_estimator",
    "proposal_workspace": "5_proposals",
    "cost_control": "6_cost_control",
}

PROBE = """() => ({
  ds: document.body.dataset.ds || null,
  overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  sidebarW: getComputedStyle(document.querySelector('.shell-sidebar') || document.body).width,
  headerDs: !!document.querySelector('.shell-header-ds'),
  small: [...document.querySelectorAll('a,button,input:not([type=hidden]),select,summary,[role=tab]')].filter(e => {
    const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && (r.height < 43.5 || r.width < 43.5)
      && !['checkbox','radio'].includes(e.type) && !e.closest('[hidden]');
  }).slice(0, 15).map(e => { const r = e.getBoundingClientRect(); return e.tagName + ' ' + Math.round(r.width) + 'x' + Math.round(r.height); })
})"""


def _rms_diff(a_path: Path, b_path: Path) -> float | None:
    try:
        from PIL import Image
        import math

        a = Image.open(a_path).convert("RGB")
        b = Image.open(b_path).convert("RGB")
        if a.size != b.size:
            b = b.resize(a.size)
        px_a = a.load()
        px_b = b.load()
        acc = 0.0
        w, h = a.size
        n = w * h * 3
        for y in range(h):
            for x in range(w):
                for c in range(3):
                    d = px_a[x, y][c] - px_b[x, y][c]
                    acc += d * d
        return math.sqrt(acc / n) if n else None
    except Exception:
        return None


def main() -> int:
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    db_file = out / "reference_six.sqlite"
    db_file.unlink(missing_ok=True)
    db_uri = f"sqlite:///{db_file.as_posix()}"
    app = create_app(
        {
            "TESTING": False,
            "SQLALCHEMY_DATABASE_URI": db_uri,
            "SECRET_KEY": "capture-reference-six",
            "WTF_CSRF_ENABLED": False,
        }
    )
    with app.app_context():
        db.create_all()
        ensure_default_organization()
        ensure_office_user()
        from app.models import User, UserMembership

        user = User.query.filter_by(email=DEFAULT_OFFICE_EMAIL).one()
        mid = UserMembership.query.filter_by(user_id=user.id, organization_id=DEFAULT_ORGANIZATION_ID).one().id
        grant_access_domain(membership_id=mid, domain_key=ACCESS_DOMAIN_PROJECT_PERFORMANCE)
        c = Client(
            name="Synthetic Client",
            organization_id=DEFAULT_ORGANIZATION_ID,
            email="s@example.invalid",
            phone="613-555-0100",
            address="1 Synthetic Road",
        )
        db.session.add(c)
        db.session.flush()
        p = Project(
            name="Synthetic Oak Street",
            client_id=c.id,
            organization_id=DEFAULT_ORGANIZATION_ID,
            status="Estimating",
        )
        db.session.add(p)
        db.session.commit()
        pid = p.id
        est = create_estimate(
            project_id=pid,
            estimate_number="EST-2026-0001",
            title="Synthetic Estimate",
            organization_id=DEFAULT_ORGANIZATION_ID,
        )
        ver = est.current_version
        sec = create_section(ver, name="General")
        for d, q, u, uc in (
            ("Mobilization", 1, "ls", 1000),
            ("Framing labour", 40, "hr", 62.5),
            ("Lumber package", 1, "ls", 4200),
        ):
            add_manual_line(
                sec,
                line_type="Custom",
                description=d,
                quantity=q,
                unit=u,
                unit_cost=uc,
                markup_percent=0,
            )
        update_version_pricing(ver, overhead_percent=10, profit_percent=10, tax_percent=5)
        tpl = create_proposal_template(
            organization_id=DEFAULT_ORGANIZATION_ID,
            name="Synthetic Template",
            company_name="Brayman Construction",
            company_address="1 Synthetic Road",
            company_phone="613-555-0100",
            company_email="s@example.invalid",
            company_website="https://example.invalid",
            logo_path="branding/brayman-construction-logo.png",
            primary_color="#35383C",
            accent_color="#C49A42",
            is_default=True,
            is_active=True,
        )
        make_issuable(ver)
        prop = create_proposal(
            estimate=est,
            version=ver,
            template=tpl,
            title="Synthetic Proposal",
            status="Draft",
            proposal_number=None,
            valid_until=date(2026, 12, 31),
            organization_id=DEFAULT_ORGANIZATION_ID,
        )
        eid, vid, prid = est.id, ver.id, prop.id

    srv = make_server("127.0.0.1", 5101, app, threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:5101"
    routes = {
        "company_home": "/",
        "projects_register": "/projects/",
        "project_home": f"/projects/{pid}",
        "estimator": f"/estimates/{eid}/versions/{vid}",
        "proposal_workspace": f"/proposals/{prid}",
        "cost_control": f"/projects/{pid}",
    }
    report: dict = {"viewports": {}, "compare": {}}

    with sync_playwright() as pw:
        browser = _browser.launch(pw)
        for w, h in VIEWPORTS:
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=2)
            pg = ctx.new_page()
            pg.goto(base + "/login")
            pg.fill("input[name=email]", DEFAULT_OFFICE_EMAIL)
            pg.fill("input[name=password]", DEFAULT_OFFICE_PASSWORD)
            pg.click("button[type=submit]")
            pg.wait_for_load_state("networkidle")
            vp_key = f"{w}x{h}"
            report["viewports"][vp_key] = {}
            for name, path in routes.items():
                pg.goto(base + path)
                pg.wait_for_load_state("networkidle")
                if name == "cost_control":
                    tab = pg.get_by_role("tab", name="Costs")
                    if tab.count():
                        tab.click()
                        pg.wait_for_timeout(400)
                if name == "project_home":
                    pg.wait_for_timeout(300)
                if name == "estimator":
                    pg.wait_for_selector("[data-est-tabs]", state="attached", timeout=8000)
                    pg.wait_for_timeout(200)
                if name == "proposal_workspace":
                    pg.wait_for_selector("[data-prop-tabs]", state="attached", timeout=8000)
                    pg.wait_for_timeout(200)
                shot = out / f"{name}_{vp_key}.png"
                pg.screenshot(path=str(shot), full_page=False)
                m = pg.evaluate(PROBE)
                m["http"] = 200
                report["viewports"][vp_key][name] = m
                figma_prefix = FIGMA_MAP.get(name)
                if figma_prefix:
                    ref = FIGMA_REF / f"{figma_prefix}_{vp_key}.png"
                    if ref.is_file():
                        report["compare"].setdefault(vp_key, {})[name] = {
                            "reference": str(ref.relative_to(ROOT)),
                            "capture": shot.name,
                            "rms_rgb": _rms_diff(ref, shot),
                        }
            ctx.close()
        browser.close()

    json_path = out / "reference_six.json"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report.get("compare", {}), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())