"""pilot-core distribution (PILOT-003): hash-pinned install, tamper refusal, no committed credentials."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WHEEL = "pilot_core-0.2.0-py3-none-any.whl"


def test_lock_names_one_exact_version_and_a_sha256():
    lock = (ROOT / "requirements-pilot.lock").read_text()
    assert re.search(r"^pilot-core==\d+\.\d+\.\d+ sha256:[0-9a-f]{64}$", lock, re.M)


def test_no_credentials_or_private_urls_in_the_distribution_files():
    for name in ("requirements-pilot.lock", "tools/install_pilot_core.sh"):
        text = (ROOT / name).read_text()
        assert not re.search(r"(ghp_|github_pat_|gho_|https://[^/\s:@]+:[^/\s@]+@)", text), name
        assert "PILOT_CORE_READ_TOKEN" in text or name.endswith(".lock")


def _wheel_dir(tmp_path):
    for candidate in (Path("/tmp/wh") / WHEEL,):
        if candidate.exists():
            d = tmp_path / "wheels"
            d.mkdir()
            shutil.copy(candidate, d / WHEEL)
            return d
    pytest.skip("release wheel not available in this environment (built by the pilot-core release workflow)")


def test_a_tampered_wheel_is_refused_and_the_pinned_wheel_installs(tmp_path):
    import sys
    d = _wheel_dir(tmp_path)
    venv = tmp_path / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, capture_output=True)   # a clean throwaway environment
    env = {"PATH": str(venv / "bin") + ":/usr/bin:/bin:/usr/local/bin", "PILOT_CORE_WHEEL_DIR": str(d), "HOME": str(tmp_path)}
    good = subprocess.run(["bash", "tools/install_pilot_core.sh"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert good.returncode == 0 and "pilot-core 0.2.0 contract 1.1" in good.stdout, good.stderr[-400:]
    (d / WHEEL).write_bytes((d / WHEEL).read_bytes() + b"x")
    venv2 = tmp_path / "venv2"
    subprocess.run([sys.executable, "-m", "venv", str(venv2)], check=True, capture_output=True)
    env["PATH"] = str(venv2 / "bin") + ":/usr/bin:/bin:/usr/local/bin"
    bad = subprocess.run(["bash", "tools/install_pilot_core.sh"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert bad.returncode != 0 and "mismatch" in bad.stdout
    assert subprocess.run([str(venv2 / "bin" / "python"), "-c", "import pilot_core"], capture_output=True).returncode != 0
