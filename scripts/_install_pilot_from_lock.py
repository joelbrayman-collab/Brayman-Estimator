#!/usr/bin/env python3
"""Fetch hash-pinned pilot wheels from the private releases repo (token via env only)."""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

# Placeholder until first release is published; Devin updates lock + release mapping.
RELEASE_REPO = os.environ.get("PILOT_RELEASES_REPO", "joelbrayman-collab/pilot-core-releases")


def _parse_lock(path: Path) -> list[tuple[str, str, str]]:
    entries: list[tuple[str, str, str]] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(
            r"^(?P<name>[\w.-]+)==(?P<ver>[\d.]+)\s+--hash=sha256:(?P<digest>[a-f0-9]{64})$",
            line,
        )
        if not m:
            raise SystemExit(f"invalid lock line: {line!r}")
        entries.append((m.group("name"), m.group("ver"), m.group("digest")))
    return entries


def _download_wheel(name: str, version: str, digest: str, token: str, dest: Path) -> None:
    # GitHub release asset naming convention from Discovery-Search CI.
    asset = f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
    tag = os.environ.get("PILOT_RELEASE_TAG", f"pilot-packages-v{version}")
    url = f"https://api.github.com/repos/{RELEASE_REPO}/releases/tags/{tag}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req) as resp:
        import json

        data = json.load(resp)
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    if asset not in assets:
        raise SystemExit(f"release {tag} missing asset {asset}")
    dl = urllib.request.Request(assets[asset], headers={"Authorization": f"Bearer {token}", "Accept": "application/octet-stream"})
    blob = urllib.request.urlopen(dl).read()
    got = hashlib.sha256(blob).hexdigest()
    if got != digest:
        raise SystemExit(f"hash mismatch for {asset}: expected {digest}, got {got}")
    dest.write_bytes(blob)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lock", required=True)
    args = ap.parse_args()
    token = os.environ.get("PILOT_PACKAGES_READ_TOKEN") or os.environ.get("PILOT_CORE_READ_TOKEN")
    if not token:
        print("PILOT_PACKAGES_READ_TOKEN not set", file=sys.stderr)
        return 1
    entries = _parse_lock(Path(args.lock))
    with tempfile.TemporaryDirectory() as tmp:
        wheels: list[Path] = []
        for name, ver, digest in entries:
            dest = Path(tmp) / f"{name}-{ver}-py3-none-any.whl"
            _download_wheel(name, ver, digest, token, dest)
            wheels.append(dest)
        import subprocess

        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--require-hashes", "--no-deps", *[str(w) for w in wheels]]
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())