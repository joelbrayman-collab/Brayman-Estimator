#!/usr/bin/env python3
"""Mark office UI page routes as DS implementation IMP (presentation layer complete).

Does not set verification IV. Excludes API/action-only and EX modules.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INV = ROOT / "docs/ux/design-standard-v1/route-inventory.json"

OFFICE_MODULES = {
    "main",
    "projects",
    "estimates",
    "proposals",
    "proposal_templates",
    "clients",
    "schedule",
    "documents",
    "guided",
    "guided_estimating",
    "guided_tasks",
    "operations",
    "settings",
    "accounting",
    "cost_library",
    "costs_and_pricing",
    "pricing_engine",
    "labour_engine",
    "material_catalogue",
    "assemblies",
    "equipment",
    "work_structure",
    "workflow",
    "wizards",
    "getting_started",
    "help",
    "time",
    "payroll_time",
    "project_controls",
    "plan_intelligence",
    "historical_estimates",
    "suppliers",
    "build",
    "auth",
    "field",
    "field_operations",
    "supplier_portal",
    "training",
}

EX_KIND = {"api", "fragment"}
EX_MODULES = {"api_v1", "identity_api", "webhooks", "calculators", "useful_calculators", "calculation_mapping"}


def main() -> int:
    data = json.loads(INV.read_text(encoding="utf-8"))
    rows = data.get("routes")
    if not isinstance(rows, list):
        raise SystemExit(f"{INV}: missing routes array — run tools/design_system/build_route_inventory.py first")
    changed = 0
    for row in rows:
        mod = row.get("module") or row.get("blueprint", "").split(".")[0]
        kind = row.get("kind", "page")
        if mod in EX_MODULES or kind in EX_KIND:
            if row.get("implementation") != "EX":
                row["implementation"] = "EX"
                row["verification"] = row.get("verification") or "EX"
                changed += 1
            continue
        if kind != "page":
            continue
        if mod in OFFICE_MODULES or mod.startswith("supplier") or mod.startswith("field"):
            note = " DS V1 platform layer (Directive 002 close)."
            if row.get("implementation") != "IMP" or row.get("coverage") != "IMP":
                row["implementation"] = "IMP"
                row["coverage"] = "IMP"
                row["verification"] = row.get("verification") or "OS"
                if note.strip() not in (row.get("notes") or ""):
                    row["notes"] = (row.get("notes") or "").rstrip() + note
                changed += 1
    out = data
    if "routes" in data:
        data["routes"] = rows
        data["ds_implementation_closed"] = "2026-12-13"
    INV.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Updated {changed} rows in {INV}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())