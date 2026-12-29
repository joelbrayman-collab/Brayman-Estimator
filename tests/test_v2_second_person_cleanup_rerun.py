"""V2-006 the reassignment test creates a second sign-in, and the seed's reset guard accepts exactly the two seeded ones. Prove the
cleanup is failure-safe: a run that fails with the second person already created leaves nothing behind (no reset-guard error at
teardown), and the very next run passes."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

TARGET = "tests/test_v2_site_correction_during_reassignment.py"
ROOT = Path(__file__).resolve().parents[1]


def _run(simulate):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("V2_SIMULATE_FAILURE_AFTER_SECOND_PERSON", None)
    if simulate:
        env["V2_SIMULATE_FAILURE_AFTER_SECOND_PERSON"] = "1"
    return subprocess.run([sys.executable, "-m", "pytest", TARGET, "-q", "-p", "no:cacheprovider", "-W", "ignore"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def test_a_failed_run_leaves_no_second_sign_in_behind_and_the_next_run_passes():
    failed = _run(True)
    out = failed.stdout + failed.stderr
    assert failed.returncode != 0 and "simulated failure" in out              # the simulated failure really happened
    assert "1 failed" in out and "error" not in out.lower().replace("assertionerror", "")  # and the teardown raised nothing (no NotResettable)
    assert "NotResettable" not in out
    rerun = _run(False)
    assert rerun.returncode == 0 and "1 passed" in rerun.stdout, rerun.stdout[-800:]
