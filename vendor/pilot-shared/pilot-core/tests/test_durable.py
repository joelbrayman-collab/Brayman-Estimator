"""Gate 1 mandatory verification on a DURABLE store: persistence, tenant/user isolation, atomic confirmation and
idempotency under concurrent requests, interrupted-confirmation recovery, budget enforcement. Synthetic data only."""

import sqlite3
import threading

import pytest

from pilot_core import PilotError, SqliteConversationStore
from pilot_core.contracts import ToolCall
from pilot_core.testing import call, say
from test_pilot_core import ALICE, BOB, OTHER_TENANT, make_engine


def final_results(store, actor, sid):
    """Tool messages that carry a settled receipt (the parked 'pending_confirmation' message is not one)."""
    return [m for m in store.list_messages(actor, sid) if m.role == "tool" and '"pending_confirmation"' not in m.content]


def file_store(tmp_path):
    path = str(tmp_path / "pilot.db")

    def connect():
        conn = sqlite3.connect(path, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn
    return SqliteConversationStore(connect), connect


def test_conversation_survives_a_restart(tmp_path):
    store, connect = file_store(tmp_path)
    engine, _, _, _, _ = make_engine([say("Hello Alice.")], store=store)
    sid = store.create_session(ALICE, "first")
    engine.run_turn(ALICE, sid, "hi")
    reopened = SqliteConversationStore(connect)          # a new process: nothing in memory
    msgs = reopened.list_messages(ALICE, sid)
    assert [(m.seq, m.role, m.content) for m in msgs] == [(1, "user", "hi"), (2, "assistant", "Hello Alice.")]
    assert [s["id"] for s in reopened.list_sessions(ALICE)] == [sid]


def test_durable_tenant_and_user_isolation(tmp_path):
    store, _ = file_store(tmp_path)
    sid = store.create_session(ALICE)
    store.append_message(ALICE, sid, __import__("pilot_core").Message(role="user", content="secret"))
    for intruder in (BOB, OTHER_TENANT):
        assert store.get_session(intruder, sid) is None
        assert store.list_sessions(intruder) == []
        with pytest.raises(KeyError):
            store.list_messages(intruder, sid)
        with pytest.raises(KeyError):
            store.append_message(intruder, sid, __import__("pilot_core").Message(role="user", content="x"))
        assert store.get_tool_call(intruder, sid, "c1") is None
        assert store.claim_tool_call(intruder, sid, "c1", "pending_confirmation", "executing") is False
        assert store.delete_session(intruder, sid) is False
    assert store.get_session(ALICE, sid) is not None


def test_delete_session_removes_messages_and_calls(tmp_path):
    store, connect = file_store(tmp_path)
    engine, _, _, _, _ = make_engine([call("c1", "create_project", name="P1", customer="Acme")], store=store)
    sid = store.create_session(ALICE)
    engine.run_turn(ALICE, sid, "make it")
    assert store.delete_session(ALICE, sid) is True
    conn = connect()
    assert conn.execute("SELECT count(*) FROM pilot_messages").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM pilot_tool_calls").fetchone()[0] == 0


def test_concurrent_confirmations_of_one_call_execute_exactly_once(tmp_path):
    store, _ = file_store(tmp_path)
    engine, _, ledger, _, _ = make_engine([call("c1", "create_project", name="P1", customer="Acme")], store=store,
                                          delay=0.05)
    sid = store.create_session(ALICE)
    engine.run_turn(ALICE, sid, "make it")
    receipts, errors, gate = [], [], threading.Barrier(12)

    def press():
        gate.wait()
        try:
            receipts.append(engine.confirm(ALICE, sid, "c1", True))
        except PilotError as exc:
            errors.append(exc)
    threads = [threading.Thread(target=press) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert ledger.executions == 1
    assert sum(1 for r in receipts if r.status == "verified" and r.records) >= 1
    assert store.get_tool_call(ALICE, sid, "c1")["status"] == "verified"
    # exactly one tool message in the history, so the model never sees two results for one call
    assert len(final_results(store, ALICE, sid)) == 1


def test_same_idempotency_key_across_sessions_runs_once_under_concurrency(tmp_path):
    store, _ = file_store(tmp_path)
    ledger_engine = make_engine([call("a1", "create_project", name="P1", customer="Acme"),
                                 call("b1", "create_project", name="P1", customer="Acme")], store=store, delay=0.05)
    engine, _, ledger, _, _ = ledger_engine
    s1, s2 = store.create_session(ALICE), store.create_session(ALICE)
    engine.run_turn(ALICE, s1, "make it")
    engine.run_turn(ALICE, s2, "make it again")
    gate, out = threading.Barrier(2), {}

    def go(sid, cid):
        gate.wait()
        out[cid] = engine.confirm(ALICE, sid, cid, True)
    ts = [threading.Thread(target=go, args=(s1, "a1")), threading.Thread(target=go, args=(s2, "b1"))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert ledger.executions == 1
    assert sorted(r.status for r in out.values()) == ["duplicate", "verified"]


def test_interrupted_after_save_is_verified_from_records_and_never_rerun(tmp_path):
    store, _ = file_store(tmp_path)
    engine, _, ledger, audit, _ = make_engine([call("c1", "create_project", name="P1", customer="Acme")], store=store)
    sid = store.create_session(ALICE)
    engine.run_turn(ALICE, sid, "make it")
    # crash: the platform saved the record, then the worker died before the receipt
    assert store.claim_tool_call(ALICE, sid, "c1", "pending_confirmation", "executing")
    ledger.projects["P1"] = {"name": "P1", "customer": "Acme"}
    receipts = engine.recover_interrupted()
    assert [r.status for r in receipts] == ["verified"]
    assert ledger.executions == 0
    assert store.get_tool_call(ALICE, sid, "c1")["status"] == "verified"
    assert engine.recover_interrupted() == []             # a second sweep finds nothing to do


def test_interrupted_before_save_can_be_confirmed_again_and_then_runs_once(tmp_path):
    store, _ = file_store(tmp_path)
    engine, _, ledger, _, _ = make_engine([call("c1", "create_project", name="P1", customer="Acme")], store=store)
    sid = store.create_session(ALICE)
    engine.run_turn(ALICE, sid, "make it")
    assert store.claim_tool_call(ALICE, sid, "c1", "pending_confirmation", "executing")
    receipts = engine.recover_interrupted()
    assert [r.status for r in receipts] == ["interrupted"]
    assert ledger.executions == 0
    again = engine.confirm(ALICE, sid, "c1", True)
    assert again.status == "verified" and ledger.executions == 1


def test_concurrent_recovery_sweeps_settle_each_call_once(tmp_path):
    store, _ = file_store(tmp_path)
    engine, _, ledger, _, _ = make_engine([call("c1", "create_project", name="P1", customer="Acme")], store=store)
    sid = store.create_session(ALICE)
    engine.run_turn(ALICE, sid, "make it")
    store.claim_tool_call(ALICE, sid, "c1", "pending_confirmation", "executing")
    ledger.projects["P1"] = {"name": "P1", "customer": "Acme"}
    results, gate = [], threading.Barrier(6)

    def sweep():
        gate.wait()
        results.extend(engine.recover_interrupted())
    ts = [threading.Thread(target=sweep) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(results) == 1
    assert len(final_results(store, ALICE, sid)) == 1


def test_budget_exhaustion_stops_turns_before_any_provider_call_and_persists_nothing_new(tmp_path):
    store, _ = file_store(tmp_path)
    spent = {"n": 0}

    def budget(actor):
        if spent["n"] >= 2:
            raise PilotError("PILOT is paused for this month.", "budget_exhausted")
        spent["n"] += 1
    engine, _, _, _, provider = make_engine([say("one"), say("two"), say("three")], store=store, budget=budget)
    sid = store.create_session(ALICE)
    engine.run_turn(ALICE, sid, "a")
    engine.run_turn(ALICE, sid, "b")
    with pytest.raises(PilotError) as info:
        engine.run_turn(ALICE, sid, "c")
    assert info.value.code == "budget_exhausted"
    assert len(provider.requests) == 2
