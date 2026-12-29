"""PILOT-003 A3 for CalibraytAI: SQLAlchemy store and Alembic revision aa56d4fe9031. Synthetic data; no provider is called."""

import threading
import time

import pytest
pytest.importorskip("pilot_core", reason="Optional PILOT provider suite requires the shared development package")

from app import create_app, db
from app.models.organization import Organization
from app.pilot.store import SqlAlchemyConversationStore
from pilot_core import (Actor, Message, PilotEngine, PilotError, PilotTool, RecordRef, ToolRegistry, VerificationResult)
from pilot_core.testing import ScriptedProvider, call, say

ALICE = Actor("1", "Alice", "org-a", "")
BOB = Actor("2", "Bob", "org-a", "")
OTHER_ORG = Actor("1", "Alice", "org-b", "")


@pytest.fixture
def app_ctx(tmp_path):
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///%s" % (tmp_path / "p.db")})
    with application.app_context():
        db.create_all()
        for oid in ("org-a", "org-b"):
            if db.session.get(Organization, oid) is None:
                db.session.add(Organization(id=oid, legal_name=oid, display_name=oid))
        db.session.commit()
        yield application


class Ledger:
    def __init__(self):
        self.executions, self.projects, self.lock = 0, {}, threading.Lock()


def make_engine(app, script, ledger, delay=0.0):
    reg = ToolRegistry()

    def create(ctx, args):
        if delay:
            time.sleep(delay)
        with ledger.lock:
            ledger.executions += 1
            ledger.projects[args["name"]] = args["name"]
        return {"summary": "Created %s." % args["name"]}

    def verify(ctx, args, out):
        return (VerificationResult(True, records=(RecordRef("project", args["name"], "/p/1", args["name"]),))
                if args["name"] in ledger.projects else VerificationResult(False, problems=("not saved",)))
    reg.register(PilotTool(
        "create_project", "Create", {"type": "object", "required": ["name"], "additionalProperties": False,
                                     "properties": {"name": {"type": "string"}}}, {"type": "object"}, create,
        mutating=True, requires_confirmation=True, verify=verify, audit_event="t.create",
        idempotency_key=lambda a, args: "%s|p|%s" % (a.tenant_id, args["name"]),
        preview=lambda ctx, args: {"name": args["name"]}))
    return PilotEngine(ScriptedProvider(script), SqlAlchemyConversationStore(), reg, model="fake", system_prompt="x")


def test_history_isolation_and_delete(app_ctx):
    store = SqlAlchemyConversationStore()
    sid = store.create_session(ALICE, "t")
    store.append_message(ALICE, sid, Message(role="user", content="secret"))
    store.append_message(ALICE, sid, Message(role="assistant", content="ok"))
    assert [(m.seq, m.content) for m in store.list_messages(ALICE, sid)] == [(1, "secret"), (2, "ok")]
    for intruder in (BOB, OTHER_ORG, Actor("1", "Alice", "org-a", "changed")):
        assert store.get_session(intruder, sid) is None and store.list_sessions(intruder) == []
        with pytest.raises(KeyError):
            store.list_messages(intruder, sid)
        assert store.delete_session(intruder, sid) is False
    assert store.delete_session(ALICE, sid) is True and store.get_session(ALICE, sid) is None


def test_concurrent_confirmations_execute_once(app_ctx):
    ledger = Ledger()
    engine = make_engine(app_ctx, [call("c1", "create_project", name="P1")], ledger, delay=0.05)
    sid = engine.store.create_session(ALICE)
    engine.run_turn(ALICE, sid, "make it")
    gate = threading.Barrier(8)

    def press():
        with app_ctx.app_context():
            gate.wait()
            try:
                engine.confirm(ALICE, sid, "c1", True)
            except PilotError:
                pass
            db.session.remove()
    ts = [threading.Thread(target=press) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert ledger.executions == 1
    assert engine.store.get_tool_call(ALICE, sid, "c1")["status"] == "verified"


def test_database_refuses_a_second_live_execution_of_one_key(app_ctx):
    ledger = Ledger()
    engine = make_engine(app_ctx, [call("a", "create_project", name="P1"), call("b", "create_project", name="P1")], ledger)
    s1, s2 = engine.store.create_session(ALICE), engine.store.create_session(ALICE)
    engine.run_turn(ALICE, s1, "x")
    engine.run_turn(ALICE, s2, "y")
    assert engine.store.claim_tool_call(ALICE, s1, "a", "pending_confirmation", "executing") is True
    assert engine.store.claim_tool_call(ALICE, s2, "b", "pending_confirmation", "executing") is False
    assert engine.confirm(ALICE, s2, "b", True).status == "duplicate"
    assert ledger.executions == 0


def test_interrupted_recovery_verifies_from_records_and_never_reruns(app_ctx):
    ledger = Ledger()
    engine = make_engine(app_ctx, [call("c1", "create_project", name="P1")], ledger)
    sid = engine.store.create_session(ALICE)
    engine.run_turn(ALICE, sid, "x")
    engine.store.claim_tool_call(ALICE, sid, "c1", "pending_confirmation", "executing")
    ledger.projects["P1"] = "P1"                    # saved, then the worker died
    assert [r.status for r in engine.recover_interrupted()] == ["verified"] and ledger.executions == 0


def test_company_reservation_race_and_release(app_ctx, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app.pilot import budget
    from app.services.scoped_settings import set_setting, SCOPE_COMPANY
    monkeypatch.setenv("PILOT_ENABLED", "1")
    set_setting("pilot.monthly_cap_cents", 2, scope_type=SCOPE_COMPANY, organization_id="org-a")
    db.session.commit()
    barrier = threading.Barrier(2)

    def race():
        with app_ctx.app_context():
            barrier.wait(timeout=10)
            try:
                return budget.reserve(ALICE)
            except PilotError as exc:
                assert exc.code == "budget_exhausted"
                return None

    with ThreadPoolExecutor(2) as pool:
        keys = list(pool.map(lambda _: race(), range(2)))
    assert keys.count(None) == 1
    hold = next(k for k in keys if k is not None)
    assert budget.spent_this_month_cents("org-a") == 2
    other = budget.reserve(OTHER_ORG)
    budget.release(OTHER_ORG, hold)
    assert budget.spent_this_month_cents("org-a") == 2
    budget.release(OTHER_ORG, other)
    budget.settle(ALICE, hold, "mock", 1, 2, 1)
    assert budget.spent_this_month_cents("org-a") == 1
    assert budget.spent_this_month_cents("org-b") == 0
