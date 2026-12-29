"""LOCAL backup and restore drill on a SYNTHETIC SQLite copy (Scenario G, local part only; not the hosted disaster-recovery test).

    python scripts/v2_backup_restore_drill.py <source.db> <work-folder>

Takes a consistent online backup with SQLite's own backup API into a NEW file in <work-folder>, checks the copy
(integrity_check, foreign_key_check, row counts of every table, a SHA-256 of the dumped content), then "restores" it to a second
NEW file and proves the two match the source. It never writes to the source, never overwrites a file, refuses a source that is not
a local file, and refuses any database that is not marked synthetic by the field-test seed (so a live database is never touched).
Prints what it did; exit code 0 only if every check passes.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import sys

MAGIC = "CALIBRAYTAI-V2-SYNTHETIC-FIELD-TEST"


class DrillError(Exception):
    pass


def _tables(con):
    return [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def fingerprint(path: str) -> dict:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = _tables(con)
        counts = {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
        digest = hashlib.sha256()
        for line in con.iterdump():
            digest.update(line.encode("utf-8"))
        return {"integrity": con.execute("PRAGMA integrity_check").fetchone()[0],
                "foreign_key_problems": len(con.execute("PRAGMA foreign_key_check").fetchall()),
                "counts": counts, "sha256": digest.hexdigest()}
    finally:
        con.close()


def _require_synthetic(path: str):
    if not os.path.isfile(path) or "://" in path:
        raise DrillError("The source must be a local database file.")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        has = con.execute("SELECT 1 FROM sqlite_master WHERE name='_synthetic_seed'").fetchone()
        magic = con.execute("SELECT magic FROM _synthetic_seed LIMIT 1").fetchone() if has else None
    except sqlite3.Error:
        magic = None
    finally:
        con.close()
    if not magic or magic[0] != MAGIC:
        raise DrillError("This database is not marked as the synthetic field-test seed. The drill will not touch it.")


def _backup(src: str, dst: str):
    if os.path.exists(dst):
        raise DrillError(f"{dst} already exists. The drill never overwrites a file.")
    s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def drill(source: str, folder: str) -> dict:
    _require_synthetic(source)
    if not os.path.isdir(folder):
        raise DrillError("The work folder must already exist.")
    before = fingerprint(source)
    backup, restored = os.path.join(folder, "backup.db"), os.path.join(folder, "restored.db")
    _backup(source, backup)
    mid = fingerprint(backup)
    _backup(backup, restored)  # the restore is a verified copy back out of the backup
    after = fingerprint(restored)
    problems = []
    for name, fp in (("backup", mid), ("restore", after)):
        if fp["integrity"] != "ok":
            problems.append(f"{name}: integrity check said {fp['integrity']}")
        if fp["foreign_key_problems"]:
            problems.append(f"{name}: {fp['foreign_key_problems']} foreign key problem(s)")
        if fp["counts"] != before["counts"]:
            problems.append(f"{name}: row counts differ from the source")
        if fp["sha256"] != before["sha256"]:
            problems.append(f"{name}: content differs from the source")
    if fingerprint(source) != before:
        problems.append("the source changed during the drill")
    return {"ok": not problems, "problems": problems, "tables": len(before["counts"]),
            "rows": sum(before["counts"].values()), "sha256": before["sha256"]}


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    try:
        result = drill(argv[1], argv[2])
    except DrillError as exc:
        print(f"Stopped: {exc}")
        return 1
    print(f"Tables {result['tables']}, rows {result['rows']}, content SHA-256 {result['sha256'][:16]}...")
    print("PASS: backup and restore match the source." if result["ok"] else "FAIL: " + "; ".join(result["problems"]))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
