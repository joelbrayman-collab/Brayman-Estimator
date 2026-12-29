"""V2 Scenario G, LOCAL part only: a consistent backup and a restore of the synthetic seed match the source exactly, and the
drill refuses anything that is not the marked synthetic seed or would overwrite a file. Not the hosted disaster-recovery test."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import v2_backup_restore_drill as drill  # noqa: E402
import v2_field_test_seed as seed  # noqa: E402


@pytest.fixture()
def seeded(tmp_path):
    path = str(tmp_path / "src.db")
    seed.build(path)
    work = tmp_path / "work"
    work.mkdir()
    yield path, str(work)
    seed._reset(path)


def test_backup_and_restore_match_the_source_and_the_source_is_untouched(seeded):
    path, work = seeded
    before = drill.fingerprint(path)
    result = drill.drill(path, work)
    assert result["ok"], result["problems"]
    assert result["tables"] > 50 and result["rows"] > 20
    assert drill.fingerprint(path) == before
    assert drill.fingerprint(str(Path(work) / "restored.db")) == before
    assert drill.main(["x", path, str(Path(work) / "never")]) == 1  # a missing work folder stops cleanly


def test_it_never_overwrites_and_refuses_a_database_that_is_not_the_synthetic_seed(seeded, tmp_path):
    path, work = seeded
    assert drill.drill(path, work)["ok"]
    with pytest.raises(drill.DrillError, match="never overwrites"):
        drill.drill(path, work)  # backup.db is already there
    live = tmp_path / "live.db"
    con = sqlite3.connect(live)
    con.execute("CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT)")
    con.execute("INSERT INTO customers (name) VALUES ('Real Customer')")
    con.commit()
    con.close()
    other = tmp_path / "w2"
    other.mkdir()
    with pytest.raises(drill.DrillError, match="not marked as the synthetic"):
        drill.drill(str(live), str(other))
    assert list(other.iterdir()) == []  # nothing was written for an unmarked database
    with pytest.raises(drill.DrillError, match="local database file"):
        drill.drill(str(tmp_path / "missing.db"), str(other))


def test_a_damaged_restore_is_caught(seeded):
    path, work = seeded
    assert drill.drill(path, work)["ok"]
    restored = Path(work) / "restored.db"
    con = sqlite3.connect(restored)
    con.execute("DELETE FROM users WHERE id = (SELECT MIN(id) FROM users)")
    con.commit()
    con.close()
    assert drill.fingerprint(str(restored))["sha256"] != drill.fingerprint(path)["sha256"]
    assert drill.fingerprint(str(restored))["counts"] != drill.fingerprint(path)["counts"]
