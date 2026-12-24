"""Revision i8a1b4d7e0f2 (V2 M1, in progress): rehearsed on a disposable SQLite database from the live revision."""
import os

import sqlalchemy as sa
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app import create_app

REVISION = "i8a1b4d7e0f2"
PRIOR = "h7f0a3c6d9e1"


def _config(db_path):
    cfg = Config("migrations/alembic.ini" if os.path.exists("migrations/alembic.ini") else "alembic.ini")
    cfg.set_main_option("script_location", "migrations")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def test_revision_follows_the_released_head_and_is_single_head():
    script = ScriptDirectory.from_config(_config(":memory:"))
    assert len(script.get_heads()) == 1
    assert script.get_revision(REVISION).down_revision == PRIOR


def test_upgrade_binds_brayman_production_wording_and_keeps_every_row(tmp_path):
    path = tmp_path / "m1.db"
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}"})
    with application.app_context():
        command.upgrade(_config(path), PRIOR)
    engine = sa.create_engine(f"sqlite:///{path}")
    with engine.begin() as c:
        c.execute(sa.text("INSERT OR IGNORE INTO organizations (id, legal_name, display_name, currency, is_active, created_at, "
                          "updated_at) VALUES ('ORG-001','B','B','CAD',1,'2026-01-01','2026-01-01')"))
        for code, auth in (("CONSENT-BRAYMAN-V1-001", "PRODUCTION"), ("CONSENT-SYNTHETIC-UAT-001", "SYNTHETIC_UAT")):
            c.execute(sa.text("INSERT OR IGNORE INTO signing_consent_versions (version_code, authority_class, body_text, "
                              "created_by_identifier, created_at) VALUES (:c,:a,'x','t','2026-01-01')"), {"c": code, "a": auth})
        before = c.execute(sa.text("SELECT id, version_code, body_text FROM signing_consent_versions ORDER BY id")).fetchall()
    with application.app_context():
        command.upgrade(_config(path), REVISION)
    with engine.begin() as c:
        rows = c.execute(sa.text("SELECT version_code, organization_id FROM signing_consent_versions ORDER BY id")).fetchall()
        after = c.execute(sa.text("SELECT id, version_code, body_text FROM signing_consent_versions ORDER BY id")).fetchall()
        assert after == before
        assert dict(rows) == {"CONSENT-BRAYMAN-V1-001": "ORG-001", "CONSENT-SYNTHETIC-UAT-001": None}
        tables = {r[0] for r in c.execute(sa.text("SELECT name FROM sqlite_master WHERE type='table'"))}
        assert {"trade_profiles", "organization_trade_profiles", "organization_lifecycle_events", "client_contacts",
                "client_locations", "scoped_settings",
                "user_totp_credentials", "user_recovery_codes", "stored_objects"} <= tables
        # every existing company is ACTIVE after the upgrade; no existing customer was copied into the new tables
        assert c.execute(sa.text("SELECT DISTINCT lifecycle_status FROM organizations")).fetchall() == [("ACTIVE",)]
        for t in ("organization_lifecycle_events", "client_contacts", "client_locations", "scoped_settings",
                  "user_totp_credentials", "user_recovery_codes", "stored_objects"):
            assert c.execute(sa.text(f"SELECT COUNT(*) FROM {t}")).scalar() == 0
        # platform-owned codes stay unique; a company-owned code may repeat another company's
        with pytest.raises(sa.exc.IntegrityError):
            c.execute(sa.text("INSERT INTO signing_consent_versions (version_code, authority_class, body_text, "
                              "created_by_identifier, created_at) VALUES ('CONSENT-SYNTHETIC-UAT-001','SYNTHETIC_UAT','x','t','2026-01-01')"))
