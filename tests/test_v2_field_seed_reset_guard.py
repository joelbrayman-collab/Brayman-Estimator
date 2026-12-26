"""The seed's --reset removes ONLY an untouched synthetic seed file. Never on an email alone. Every case uses a NEW disposable
path under pytest's tmp_path; nothing existing is touched."""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import v2_field_test_seed as seed  # noqa: E402


@pytest.fixture()
def built(tmp_path):
    path = str(tmp_path / "ft.db")
    out = seed.build(path)
    return path, out


def _sql(path, sql, *args):
    con = sqlite3.connect(path)
    con.execute(sql, args)
    con.commit()
    con.close()


def test_a_fresh_seed_file_is_resettable_and_gone_afterwards(built):
    path, out = built
    with out["app"].app_context():
        from app import db
        db.engine.dispose()
    assert seed.check_resettable(path) == os.path.abspath(path)
    seed._reset(path)
    assert not os.path.exists(path)


def test_an_unmarked_file_with_the_synthetic_email_is_refused(tmp_path):
    path = tmp_path / "unmarked.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE users (email TEXT)")
    con.execute("INSERT INTO users VALUES ('office@synthetic.test')")
    con.commit(); con.close()
    with pytest.raises(seed.NotResettable, match="no marker|does not look"):
        seed.check_resettable(str(path))
    assert path.exists()


def test_marker_without_the_pragma_or_pragma_without_marker_is_refused(built):
    path, out = built
    with out["app"].app_context():
        from app import db
        db.engine.dispose()
    _sql(path, "PRAGMA application_id = 1")
    with pytest.raises(seed.NotResettable, match="no marker"):
        seed.check_resettable(path)
    _sql(path, f"PRAGMA application_id = {seed.APPLICATION_ID}")
    _sql(path, "DELETE FROM _synthetic_seed")
    with pytest.raises(seed.NotResettable, match="no marker"):
        seed.check_resettable(path)
    assert os.path.exists(path)


@pytest.mark.parametrize("sql,args,why", [
    ("INSERT INTO organizations (id, legal_name, display_name, currency, is_active, created_at, updated_at) VALUES ('ORG-REAL', 'Real Co', 'Real Co', 'CAD', 1, '2026-12-26 00:00:00', '2026-12-26 00:00:00')", (), "companies"),
    ("UPDATE users SET email = 'someone@realcompany.com' WHERE email = 'tech@synthetic.test'", (), "sign-ins"),
    ("UPDATE clients SET email = 'owner@realcustomer.com'", (), "not synthetic"),
])
def test_real_looking_data_makes_it_active_and_is_refused(built, sql, args, why):
    path, out = built
    with out["app"].app_context():
        from app import db
        db.engine.dispose()
    _sql(path, sql, *args)
    with pytest.raises(seed.NotResettable, match=why):
        seed.check_resettable(path)
    assert os.path.exists(path)


def test_an_email_that_was_really_sent_makes_it_active(built):
    path, out = built
    with out["app"].app_context():
        from app import db
        db.engine.dispose()
    _sql(path, "UPDATE transactional_messages SET status = 'ACCEPTED' WHERE id = (SELECT MIN(id) FROM transactional_messages)")
    with pytest.raises(seed.NotResettable, match="not just captured"):
        seed.check_resettable(path)


def test_a_file_held_open_by_a_writer_is_refused_and_a_link_or_app_folder_path_is_refused(built, tmp_path):
    path, out = built
    with out["app"].app_context():
        from app import db
        db.engine.dispose()
    holder = sqlite3.connect(path)
    holder.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(seed.NotResettable, match="in use|could not|unsaved"):
            seed.check_resettable(path)
    finally:
        holder.rollback(); holder.close()
    link = tmp_path / "link.db"
    os.symlink(path, link)
    with pytest.raises(seed.NotResettable, match="symbolic link"):
        seed.check_resettable(str(link))
    inside = Path(seed.ROOT) / "instance" / "x.db"
    with pytest.raises(seed.NotResettable, match="application folders|not an existing"):
        seed.check_resettable(str(inside))
    assert os.path.exists(path)


def test_reset_never_deletes_a_missing_directory_or_non_db_path(tmp_path):
    for target in (tmp_path, tmp_path / "nope.db", tmp_path / "file.txt"):
        if target.name == "file.txt":
            target.write_text("x")
        with pytest.raises(seed.NotResettable):
            seed.check_resettable(str(target))
    assert (tmp_path / "file.txt").exists()
