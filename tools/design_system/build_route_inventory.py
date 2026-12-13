#!/usr/bin/env python3
"""Emit platform route inventory for Design Standard V1 coverage register.

Counts every @*_bp.route decorator in app/routes and classifies kind (page vs api vs action).
Output: docs/ux/design-standard-v1/route-inventory.json and appends summary to register workflow.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTE_FILES = [
    ROOT / "app" / "routes",
    ROOT / "app" / "project_controls" / "routes.py",
    ROOT / "app" / "plan_intelligence" / "routes.py",
    ROOT / "app" / "__init__.py",
]
OUT = ROOT / "docs" / "ux" / "design-standard-v1" / "route-inventory.json"

ROUTE_RE = re.compile(
    r"@(?P<bp>\w+_bp|app)\.route\(\s*['\"](?P<path>[^'\"]+)['\"]",
    re.MULTILINE,
)
METHODS_RE = re.compile(r"methods\s*=\s*\[([^\]]+)\]")


def classify(path: str, file: str) -> str:
    if file.endswith("api_v1.py") or "/api_" in file or path.startswith("/api"):
        return "api"
    if "<" in path and path.count("/") <= 2 and path.endswith(("/submit", "/save", "/delete", "/toggle")):
        return "action"
    if any(x in path for x in (".json", "/export", "/download", "/upload", "/webhook")):
        return "action"
    if "GET" in file and "POST" in file:
        pass
    if path in ("/attention/count", "/session/status", "/session/keepalive", "/cal/find"):
        return "fragment"
    return "page"


def screen_for(module: str, path: str, kind: str) -> str:
    if kind in ("api", "fragment"):
        return "API / fragment"
    if kind == "action":
        return "Workflow action"
    mapping = {
        "main": "Company Home",
        "projects": "Projects / Project Home",
        "estimates": "Estimator",
        "proposals": "Proposal workspace",
        "costs_and_pricing": "Cost Control",
        "schedule": "Schedule",
        "clients": "Clients",
        "documents": "Documents",
        "field": "Field Crew",
        "field_operations": "Field Crew",
        "training": "Training Centre",
        "auth": "Login / session",
        "supplier_portal": "Supplier Hub",
        "supplier_office": "Supplier Hub",
        "calculators": "Calculators (EX)",
        "help": "Help",
        "settings": "Settings",
        "plan_intelligence": "Plan intelligence",
        "project_controls": "Project controls / Cost Control",
    }
    return mapping.get(module, f"Office — {module}")


def implementation_default(module: str, kind: str) -> str:
    if kind in ("api", "fragment"):
        return "EX"
    if module in ("calculators", "useful_calculators", "calculation_mapping", "calculation_mapping_trades"):
        return "EX"
    if module in ("main", "projects") and kind == "page":
        return "IMP"
    return "OS"


def main() -> None:
    py_files: list[Path] = []
    for spec in ROUTE_FILES:
        if spec.is_dir():
            py_files.extend(sorted(spec.rglob("*.py")))
        elif spec.is_file():
            py_files.append(spec)
    rows = []
    for py in py_files:
        text = py.read_text(encoding="utf-8", errors="replace")
        rel = py.relative_to(ROOT).as_posix()
        for m in ROUTE_RE.finditer(text):
            path = m.group("path")
            rows.append(
                {
                    "blueprint": m.group("bp"),
                    "path": path,
                    "file": rel,
                    "module": py.stem,
                    "kind": classify(path, rel),
                    "coverage": "OS",
                    "implementation": "OS",
                    "verification": "OS",
                    "notes": "",
                }
            )
    # stable dedupe: same bp+path from one file only once
    seen: set[tuple[str, str, str]] = set()
    unique = []
    for r in rows:
        key = (r["blueprint"], r["path"], r["file"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(r)

    for r in unique:
        r["screen"] = screen_for(r["module"], r["path"], r["kind"])
        impl = implementation_default(r["module"], r["kind"])
        r["implementation"] = impl
        r["coverage"] = "OS"
        r["verification"] = "EX" if impl == "EX" and r["kind"] in ("api", "fragment") else "OS"

    routes_only = sum(1 for r in unique if r["file"].startswith("app/routes/"))
    kinds = Counter(r["kind"] for r in unique)
    payload = {
        "generated_from": "app/routes, project_controls/routes.py, plan_intelligence/routes.py, app/__init__.py (@*_bp.route|@app.route)",
        "route_decorator_count": len(rows),
        "unique_route_entries": len(unique),
        "app_routes_unique_entries": routes_only,
        "kinds": dict(kinds),
        "routes": unique,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)} ({len(unique)} unique entries, {len(rows)} decorators)")


if __name__ == "__main__":
    main()