#!/usr/bin/env bash
# Sync authoritative PILOT packages from Discovery-Search (single source — do not edit vendor copy by hand).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DS_ROOT="${DISCOVERY_SEARCH_ROOT:-$ROOT/../discovery-search}"
if [[ ! -d "$DS_ROOT/packages/pilot-core" ]]; then
  echo "Set DISCOVERY_SEARCH_ROOT to the Discovery-Search checkout." >&2
  exit 1
fi
mkdir -p "$ROOT/vendor/pilot-shared"
rsync -a --delete "$DS_ROOT/packages/pilot-core/" "$ROOT/vendor/pilot-shared/pilot-core/"
rsync -a --delete "$DS_ROOT/packages/pilot-ui/" "$ROOT/vendor/pilot-shared/pilot-ui/"
git -C "$DS_ROOT" rev-parse HEAD > "$ROOT/vendor/pilot-shared/PINNED_SHA"
echo "Vendored pilot packages from $DS_ROOT at $(cat "$ROOT/vendor/pilot-shared/PINNED_SHA")"