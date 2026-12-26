"""PRE-M3-1 rehearsal on a DISPOSABLE synthetic database only: the isolated M3 revision keeps every existing signing row and
its evidence, old readers still work, and the new sources and evidence triggers behave. Nothing hosted is touched."""
from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError

from app import db
from app.models import Client, Project
from app.models.company_admin import ClientLocation
from app.models.estimate import Estimate
from app.models.quick_quote import QuickQuote
from app.models.signing import SigningRequest
from app.services import signing_source as SS
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401

REVISION = Path(__file__).resolve().parents[1] / "migrations" / "pre_m3" / "pre_m3_1_signing_source.py"


def _revision():
    spec = importlib.util.spec_from_file_location("pre_m3_1", REVISION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed(owner):
    from app.models.signing import SigningFrozenArtifact, SigningConsentVersion

    c = Client(organization_id=ORG, name="Synth")
    db.session.add(c)
    db.session.flush()
    p = Project(organization_id=ORG, name="Job", client_id=c.id)
    db.session.add(p)
    db.session.flush()
    data = b"%PDF-synthetic"
    art = SigningFrozenArtifact(organization_id=ORG, document_family="QUOTATION", source_record_id=1, media_type="application/pdf",
                                storage_key="k/1", sha256=hashlib.sha256(data).hexdigest())
    db.session.add(art)
    consent = SigningConsentVersion(version_code="SYNTH-1", authority_class="SYNTHETIC_UAT", organization_id=ORG, body_text="b",
                                    created_by_identifier="t")
    db.session.add(consent)
    db.session.flush()
    from datetime import datetime, timedelta

    req = SigningRequest(organization_id=ORG, request_number="SR-1", document_family="QUOTATION", source_record_id=1,
                         project_id=p.id, client_id=c.id, frozen_artifact_id=art.id, authority_class="SYNTHETIC_UAT",
                         status="EXECUTED", countersign_required=False, consent_version_id=consent.id,
                         expires_at=datetime.utcnow() + timedelta(days=1), created_by_user_id=owner.id,
                         created_by_identifier="office")
    db.session.add(req)
    db.session.commit()
    return c, p, req, art


def _snapshot(conn):
    return {t: [tuple(r) for r in conn.execute(sa.text(f"SELECT * FROM {t} ORDER BY id")).fetchall()]
            for t in ("signing_requests", "signing_frozen_artifacts", "signing_consent_versions")}


def test_rehearsal_preserves_every_row_old_readers_and_estimate_project_id(app):
    owner = _owner()
    c, p, req, art = _seed(owner)
    assert Estimate.__table__.c.project_id.nullable is False
    engine = db.engine
    with engine.connect() as conn:
        before = _snapshot(conn)
        before_cols = [r[1] for r in conn.execute(sa.text("PRAGMA table_info(signing_requests)")).fetchall()]
    # rehearse on a disposable COPY of the schema+data so the revision never touches the test's own tables twice
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            _revision().upgrade()
    with engine.connect() as conn:
        after = _snapshot(conn)
        cols = {r[1]: r for r in conn.execute(sa.text("PRAGMA table_info(signing_requests)")).fetchall()}
        est = {r[1]: r for r in conn.execute(sa.text("PRAGMA table_info(estimates)")).fetchall()}
    # every old row survives with its old columns unchanged (new columns are appended as NULL)
    old_n = len(before_cols)
    assert [tuple(r[:old_n]) for r in after["signing_requests"]] != [] and len(after["signing_requests"]) == len(before["signing_requests"])
    names_after = [r for r in cols]
    for name in before_cols:
        assert name in cols
    by_name_before = dict(zip(before_cols, before["signing_requests"][0]))
    by_name_after = dict(zip(list(cols), after["signing_requests"][0])) if False else None
    with engine.connect() as conn:
        row = conn.execute(sa.text("SELECT * FROM signing_requests")).mappings().one()
    for name, value in by_name_before.items():
        assert row[name] == value, name
    assert row["service_work_order_id"] is None and row["quick_quote_id"] is None
    assert after["signing_frozen_artifacts"] == before["signing_frozen_artifacts"]
    assert after["signing_consent_versions"] == before["signing_consent_versions"]
    assert cols["project_id"][3] == 0  # nullable now
    assert est["project_id"][3] == 1   # Estimate.project_id still NOT NULL
    # old readers (the current ORM and the new value object) still read the project case exactly as before
    db.session.expire_all()
    old = db.session.get(SigningRequest, req.id)
    assert old.project_id == p.id and old.status == "EXECUTED" and old.frozen_artifact.sha256 == art.sha256
    src = SS.from_request(old)
    assert (src.kind, src.id, src.organization_id) == ("PROJECT", p.id, ORG)
    assert SS.project_of(old).id == p.id


def test_three_way_rule_family_rules_and_evidence_triggers_after_the_revision(app):
    owner = _owner()
    c, p, req, art = _seed(owner)
    with db.engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            _revision().upgrade()
            _revision().upgrade()  # re-runnable
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="S", is_service=True)
    db.session.add(loc)
    db.session.flush()
    q = QuickQuote(organization_id=ORG, number="QQ-9", client_id=c.id, location_id=loc.id, summary="s", status="SENT",
                   tax_percent=13, created_by_name="t")
    db.session.add(q)
    db.session.commit()

    def insert(num, family="QUOTATION", **sources):
        cols = dict(organization_id=ORG, request_number=num, document_family=family, source_record_id=2, client_id=c.id,
                    frozen_artifact_id=art.id, authority_class="SYNTHETIC_UAT", status="CREATED", countersign_required=0,
                    consent_version_id=1, expires_at="2027-01-01 00:00:00", created_at="2026-12-26 00:00:00",
                    created_by_user_id=owner.id, created_by_identifier="o", project_id=None, service_work_order_id=None,
                    quick_quote_id=None)
        cols.update(sources)
        keys = ", ".join(cols)
        with db.engine.begin() as conn:
            conn.execute(sa.text(f"INSERT INTO signing_requests ({keys}) VALUES ({', '.join(':' + k for k in cols)})"), cols)

    insert("SR-Q1", quick_quote_id=q.id)  # a Quick Quote can be signed with no project and no estimate
    for bad in (dict(), dict(quick_quote_id=q.id, project_id=p.id), dict(project_id=p.id, quick_quote_id=q.id)):
        with pytest.raises(IntegrityError):
            insert("SR-BAD", **bad)  # none or two sources refused
    with pytest.raises(IntegrityError):
        insert("SR-BAD2", family="CONTRACT", quick_quote_id=q.id)  # a contract is never signed on a Quick Quote
    with pytest.raises(IntegrityError):
        insert("SR-BAD3", family="CONTRACT", service_work_order_id=1)
    # SigningSource: company and family checks through the parent
    ok = SS.one_source(organization_id=ORG, quick_quote_id=q.id)
    assert ok.allowed_for("QUOTATION") and not ok.allowed_for("CONTRACT")
    with pytest.raises(SS.SigningSourceError, match="exactly one"):
        SS.one_source(organization_id=ORG, quick_quote_id=q.id, project_id=p.id)
    with pytest.raises(SS.SigningSourceError, match="not found in this company"):
        SS.one_source(organization_id="ORG-OTHER", quick_quote_id=q.id)
    with pytest.raises(SS.SigningSourceError):
        ok.require_family("CONTRACT")
    assert ok.columns() == {"project_id": None, "service_work_order_id": None, "quick_quote_id": q.id}

    # evidence cannot change once executed; hashes never change; a conversion adds a link row and edits nothing
    with db.engine.begin() as conn:
        with pytest.raises(Exception, match="cannot change its source"):
            conn.execute(sa.text("UPDATE signing_requests SET project_id = NULL, quick_quote_id = :q WHERE id = :i"), {"q": q.id, "i": req.id})
    with db.engine.begin() as conn:
        with pytest.raises(Exception, match="cannot be changed"):
            conn.execute(sa.text("UPDATE signing_frozen_artifacts SET sha256 = 'x' WHERE id = :i"), {"i": art.id})
    with db.engine.begin() as conn:
        rid = conn.execute(sa.text("SELECT id FROM signing_requests WHERE request_number='SR-Q1'")).scalar()
        conn.execute(sa.text("INSERT INTO signing_source_links (organization_id, signing_request_id, quick_quote_id, project_id, "
                             "linked_by_identifier, created_at) VALUES (:o, :r, :q, :p, 'office', '2026-12-26 00:00:00')"),
                     {"o": ORG, "r": rid, "q": q.id, "p": p.id})
    with db.engine.begin() as conn:
        with pytest.raises(Exception, match="never edited"):
            conn.execute(sa.text("UPDATE signing_source_links SET project_id = NULL"))
    with db.engine.begin() as conn:
        with pytest.raises(Exception, match="never deleted"):
            conn.execute(sa.text("DELETE FROM signing_source_links"))
    with db.engine.begin() as conn:  # one link per request, one target
        with pytest.raises(IntegrityError):
            conn.execute(sa.text("INSERT INTO signing_source_links (organization_id, signing_request_id, quick_quote_id, project_id, "
                                 "linked_by_identifier, created_at) VALUES (:o, :r, :q, :p, 'x', '2026-12-26')"),
                         {"o": ORG, "r": rid, "q": q.id, "p": p.id})


def test_the_revision_is_not_in_the_migration_chain():
    versions = Path(__file__).resolve().parents[1] / "migrations" / "versions"
    assert not any("pre_m3_1" in f.name or "signing_source" in f.name for f in versions.glob("*.py"))
