"""Synthetic Git trees only. No network, hosted services or deployment."""
import hashlib
from pathlib import Path
import subprocess

import pytest

from tools.release import release_paths as gate


@pytest.fixture
def transition(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()
    def commit():
        git("add", "-f", ".")
        git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
            "commit", "--no-gpg-sign", "-qm", "fixture")
        return git("rev-parse", "HEAD")
    git("init", "-q")
    Path("docs").mkdir()
    Path("docs/a").write_text("base")
    base = commit()
    monkeypatch.setattr(gate, "BASE", base)
    monkeypatch.setattr(gate, "V2_FILES", {p:hashlib.sha256(p.encode()).hexdigest() for p in gate.V2_FILES})
    for name in gate.V2_FILES:
        path = Path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    return base, commit


def test_complete_transition(transition):
    base, commit = transition
    candidate = commit()
    gate.validate(base, candidate, gate.TARGET)
    for target in ("", "000000000000"):
        with pytest.raises(ValueError):
            gate.validate(base, candidate, target)


@pytest.mark.parametrize("change", ["modified", "deleted", "executable", "symlink", "extra", "renamed"])
def test_reject_changed_transition(transition, change):
    base, commit = transition
    path = Path("scripts/v2_field_test_seed.py")
    if change == "modified":
        path.write_text("different")
    elif change == "deleted":
        path.unlink()
    elif change == "executable":
        path.chmod(0o755)
    elif change == "symlink":
        path.unlink()
        path.symlink_to("../docs/a")
    elif change == "extra":
        Path("migrations/pre_m3/extra.py").write_text("")
    else:
        path.rename("tools-copy")
    with pytest.raises(ValueError):
        gate.validate(base, commit(), gate.TARGET)


def test_ordinary_release_still_restricts_paths(transition):
    _, commit = transition
    base = commit()
    Path("docs/a").write_text("new")
    gate.validate(base, commit(), "")
    Path("scripts/another.py").write_text("unreviewed")
    with pytest.raises(ValueError):
        gate.validate(base, commit(), "")
