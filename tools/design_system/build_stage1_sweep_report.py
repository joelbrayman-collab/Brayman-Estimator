#!/usr/bin/env python3
"""Self-contained Stage 1 sweep gallery (embedded PNGs) for progressive DS verification.

Usage:
  python3 tools/design_system/capture_modules.py /tmp/stage1 --sweep
  python3 tools/design_system/build_stage1_sweep_report.py \\
      --capture-dir /tmp/stage1 \\
      --out docs/ux/design-standard-v1/acceptance/stage1-sweep-report-20261213.html
"""
from __future__ import annotations

import argparse
import base64
import html
import json
from pathlib import Path


def _b64(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--device", default="desktop")
    args = parser.parse_args()
    cap = args.capture_dir.resolve()
    metrics_path = cap / "sweep.json"
    metrics = json.loads(metrics_path.read_text(encoding="utf-8")) if metrics_path.is_file() else {}
    shots = sorted(cap.glob(f"*_{args.device}.png"))
    pages = []
    for shot in shots:
        key = shot.name[: -len(f"_{args.device}.png")]
        m = metrics.get(f"{args.device}_{key}", {})
        meta = f"HTTP {m.get('http', '—')} · overflowX {m.get('overflowX', '—')} · small targets {len(m.get('small') or [])}"
        pages.append(
            f'<section class="page"><h2>{html.escape(key.replace("_", " / "))}</h2>'
            f'<p class="meta">{html.escape(meta)}</p>'
            f'<img alt="" src="{_b64(shot)}" /></section>'
        )
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Stage 1 sweep — {html.escape(args.device)}</title>
<style>
@page {{ size: landscape; margin: 8mm; }}
body {{ font-family: Inter, system-ui, sans-serif; margin: 0; background: #f5f5f3; color: #35383c; }}
.cover {{ padding: 20px 24px; background: #fff; border-bottom: 1px solid #e1dfd9; }}
.page {{ page-break-after: always; padding: 12px 16px; background: #fff; margin: 12px auto; max-width: 1400px; }}
.meta {{ font-size: 12px; color: #555b62; margin: 0 0 8px; }}
img {{ width: 100%; height: auto; border: 1px solid #e1dfd9; border-radius: 6px; }}
h2 {{ margin: 0 0 4px; font-size: 16px; }}
</style></head><body>
<div class="cover"><h1>Design Standard V1 — Stage 1 office sweep</h1>
<p class="meta">Device: {html.escape(args.device)} · IMP only · IV requires Devin · Production unauthorized</p></div>
{''.join(pages)}
</body></html>"""
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(doc, encoding="utf-8")
    print(f"Wrote {args.out} ({len(pages)} pages, {args.out.stat().st_size / (1024 * 1024):.1f} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())