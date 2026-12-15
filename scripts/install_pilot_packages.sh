#!/usr/bin/env bash
# Install hash-pinned pilot-core + pilot-ui-shared wheels (Gate 2 Option A). No credentials in git.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOCK="${PILOT_REQUIREMENTS_LOCK:-$ROOT/requirements-pilot.lock}"
DS_ROOT="${DISCOVERY_SEARCH_ROOT:-$ROOT/../discovery-search}"

if [[ -f "$LOCK" ]] && grep -qE '^[^#[:space:]]' "$LOCK" && [[ -n "${PILOT_PACKAGES_READ_TOKEN:-${PILOT_CORE_READ_TOKEN:-}}" ]]; then
  # Production path: download wheels named in requirements-pilot.lock, verify hashes, pip install --no-deps.
  # Devin wires PILOT_PACKAGES_READ_TOKEN on Render; release assets live in private pilot-core-releases.
  exec python3 "$ROOT/scripts/_install_pilot_from_lock.py" --lock "$LOCK"
fi

if [[ -d "$DS_ROOT/packages/pilot-core" ]]; then
  echo "Local dev: editable install from Discovery-Search at $DS_ROOT" >&2
  python3 -m pip install -q -e "$DS_ROOT/packages/pilot-core" -e "$DS_ROOT/packages/pilot-ui"
  exit 0
fi

echo "No requirements-pilot.lock + token and no DISCOVERY_SEARCH_ROOT checkout." >&2
echo "Run from a machine with pilot wheels configured or set DISCOVERY_SEARCH_ROOT." >&2
exit 1