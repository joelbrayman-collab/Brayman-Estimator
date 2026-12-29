#!/usr/bin/env bash
# Install the hash-pinned pilot-core wheel named in requirements-pilot.lock (PILOT-003).
# Source: PILOT_CORE_WHEEL_DIR (a directory holding the wheel; offline/tests) or the private artifact-only repository
# joelbrayman-collab/pilot-core-releases, read with PILOT_CORE_READ_TOKEN (a read-only secret in the host's environment;
# never in git, never printed). The install FAILS if the wheel's SHA-256 differs from the pin.
set -euo pipefail
cd "$(dirname "$0")/.."
LOCK="${PILOT_CORE_LOCK:-requirements-pilot.lock}"
line="$(grep -E '^pilot-core==' "$LOCK" | head -1)"
[ -n "$line" ] || { echo "pilot-core is not pinned in $LOCK"; exit 1; }
version="${line#pilot-core==}"; version="${version%% *}"
digest="${line##*sha256:}"
wheel="pilot_core-${version}-py3-none-any.whl"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
if [ -n "${PILOT_CORE_WHEEL_DIR:-}" ]; then
  cp "${PILOT_CORE_WHEEL_DIR}/${wheel}" "$work/${wheel}"
else
  : "${PILOT_CORE_READ_TOKEN:?PILOT_CORE_READ_TOKEN is not set}"
  api="https://api.github.com/repos/joelbrayman-collab/pilot-core-releases"
  asset_id="$(curl -fsS -H "Authorization: Bearer ${PILOT_CORE_READ_TOKEN}" -H "Accept: application/vnd.github+json" \
      "${api}/releases/tags/pilot-core-v${version}" \
      | python3 -c "import json,sys; n=sys.argv[1]; print(next(a['id'] for a in json.load(sys.stdin)['assets'] if a['name']==n))" "$wheel")"
  curl -fsSL -H "Authorization: Bearer ${PILOT_CORE_READ_TOKEN}" -H "Accept: application/octet-stream" \
      -o "$work/${wheel}" "${api}/releases/assets/${asset_id}"
fi
actual="$(sha256sum "$work/${wheel}" | cut -d' ' -f1)"
[ "$actual" = "$digest" ] || { echo "pilot-core ${version}: SHA-256 mismatch (expected ${digest}, got ${actual}). Nothing installed."; exit 1; }
printf 'pilot-core @ file://%s/%s --hash=sha256:%s\n' "$work" "$wheel" "$digest" > "$work/req.txt"
python -m pip install --no-deps --require-hashes -r "$work/req.txt"
python -c "import pilot_core; print('pilot-core', pilot_core.__version__, 'contract', pilot_core.CONTRACT_VERSION)"
