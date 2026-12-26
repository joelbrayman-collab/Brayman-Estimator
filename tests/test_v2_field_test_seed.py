"""The synthetic field-test set-up is repeatable, refuses an existing database, and leaves email captured."""
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "v2_field_test_seed.py"


def _run(path):
    return subprocess.run([sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True, timeout=300)


def test_seed_builds_a_fresh_synthetic_set_and_refuses_to_overwrite(tmp_path):
    db = tmp_path / "field.db"
    first = _run(db)
    assert first.returncode == 0, first.stderr[-800:]
    for needle in ("/service/quotes", "/field/today", "/service-quote/", "/warranty", "CAPTURED, not sent", "SC-0001", "QQ-0001"):
        assert needle in first.stdout
    again = _run(db)
    assert again.returncode != 0 and "already exists" in (again.stdout + again.stderr)
    assert _run(tmp_path / "second.db").returncode == 0  # repeatable with a new file
    assert _run("sqlite:///x").returncode != 0
