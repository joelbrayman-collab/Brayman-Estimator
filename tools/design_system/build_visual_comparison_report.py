#!/usr/bin/env python3
"""Self-contained landscape visual comparison (Figma reference vs implementation capture).

Embeds PNGs as data URIs so the report opens correctly from file:// or email attachments.

Usage:
  python3 tools/design_system/build_visual_comparison_report.py \\
      --capture-dir docs/ux/design-standard-v1/acceptance/captures-cursor-20261213 \\
      --out docs/ux/design-standard-v1/acceptance/visual-comparison-report-20261213.html \\
      --viewport 1440x900
"""
from __future__ import annotations

import argparse
import base64
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIGMA_REF = ROOT / "docs/design-reference/calibraytai-figma-handoff-v1/reference-screenshots"

PAGES = (
    ("company_home", "1 — Company Home", "1_company_home"),
    ("projects_register", "2 — Projects register", "2_projects_register"),
    ("project_home", "3 — Project Home", "3_project_home"),
    ("estimator", "4 — Estimator workspace", "4_estimator"),
    ("proposal_workspace", "5 — Proposal workspace", "5_proposals"),
    ("cost_control", "6 — Cost Control", "6_cost_control"),
)


def _b64_uri(path: Path) -> str:
    raw = path.read_bytes()
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def build_html(*, capture_dir: Path, viewport: str, metrics_path: Path | None) -> str:
    capture_dir = capture_dir.resolve()
    metrics: dict = {}
    if metrics_path and metrics_path.is_file():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))

    pages_html: list[str] = []
    generated = __import__("datetime").datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
    for key, title, figma_prefix in PAGES:
        impl = capture_dir / f"{key}_{viewport}.png"
        ref = FIGMA_REF / f"{figma_prefix}_{viewport}.png"
        if not impl.is_file():
            raise SystemExit(f"Missing implementation capture: {impl}")
        if not ref.is_file():
            raise SystemExit(f"Missing Figma reference: {ref}")
        m = (metrics.get("viewports") or {}).get(viewport, {}).get(key, {})
        rms = ((metrics.get("compare") or {}).get(viewport, {}) or {}).get(key, {})
        meta_bits = []
        if m.get("ds") == "1":
            meta_bits.append("data-ds=1")
        if m.get("overflowX", 0) == 0:
            meta_bits.append("no horizontal overflow")
        else:
            meta_bits.append(f"overflowX={m.get('overflowX')}")
        if rms.get("rms_rgb") is not None:
            meta_bits.append(f"RMS RGB≈{rms['rms_rgb']:.1f}")
        meta = " · ".join(meta_bits) if meta_bits else "Implementation vs approved Figma reference"
        pages_html.append(
            f"""
<section class="page" id="{html.escape(key)}">
  <header class="page-head">
    <h1>{html.escape(title)}</h1>
    <p class="meta">{html.escape(meta)} · viewport {html.escape(viewport)}</p>
  </header>
  <div class="pair">
    <figure>
      <figcaption>Figma reference (approved)</figcaption>
      <img alt="Figma reference {html.escape(title)}" src="{_b64_uri(ref)}" />
    </figure>
    <figure>
      <figcaption>Implementation (Cursor capture)</figcaption>
      <img alt="Implementation {html.escape(title)}" src="{_b64_uri(impl)}" />
    </figure>
  </div>
</section>"""
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Design Standard V1 — Visual comparison ({viewport})</title>
  <style>
    @page {{ size: landscape; margin: 10mm; }}
    * {{ box-sizing: border-box; }}
    body {{ font-family: Inter, system-ui, sans-serif; margin: 0; color: #35383c; background: #f5f5f3; }}
    .cover {{ page-break-after: always; padding: 24px 32px; min-height: 100vh; }}
  body > .cover {{ min-height: auto; }}
    h1 {{ margin: 0 0 8px; font-size: 22px; }}
    .meta {{ margin: 0; font-size: 12px; color: #555b62; }}
    .page {{ page-break-after: always; padding: 12px 16px 20px; background: #fff; }}
    .page-head {{ margin-bottom: 8px; border-bottom: 1px solid #e1dfd9; padding-bottom: 6px; }}
    .pair {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; align-items: start; }}
    figure {{ margin: 0; border: 1px solid #e1dfd9; border-radius: 6px; overflow: hidden; background: #fff; }}
    figcaption {{ font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .04em; padding: 6px 8px; background: #f5f5f3; border-bottom: 1px solid #e1dfd9; color: #555b62; }}
    img {{ display: block; width: 100%; height: auto; }}
    @media screen {{
      .page {{ max-width: 1400px; margin: 16px auto; box-shadow: 0 1px 4px rgba(0,0,0,.08); border-radius: 8px; }}
    }}
  </style>
</head>
<body>
  <section class="cover">
    <h1>CalibraytAI Design Standard V1 — Preliminary visual comparison</h1>
    <p class="meta">Generated {generated}. One landscape page per workspace. Images embedded (self-contained).</p>
    <p class="meta">Status: IMP only — independent visual verification (IV) remains with Devin. Production unauthorized.</p>
    <p class="meta">Sidebar token check: <code>#45494D</code> graphite · typography Inter (interface).</p>
  </section>
  {''.join(pages_html)}
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--viewport", default="1440x900")
    parser.add_argument("--metrics", type=Path, default=None, help="reference_six.json from capture run")
    args = parser.parse_args()
    metrics = args.metrics
    if metrics is None:
        candidate = args.capture_dir / "reference_six.json"
        metrics = candidate if candidate.is_file() else None
    html_doc = build_html(capture_dir=args.capture_dir, viewport=args.viewport, metrics_path=metrics)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html_doc, encoding="utf-8")
    size_mb = args.out.stat().st_size / (1024 * 1024)
    print(f"Wrote {args.out} ({size_mb:.1f} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())