"""V2-006 G/H: the four-trade field week can be thrown away and built again after real use, and a half-done reset is retried safely.
Used by the Office screens (a credit, a final invoice, a payment, a closed job; a call, its time, its invoice) the file is still a seed file
and resets to exactly what a first build gives; a file that now holds a second company, an unmarked file, a missing marker or a file
somebody is writing is refused and left alone. Every path is a NEW disposable one under tmp_path."""
import os
import sqlite3
import sys
from pathlib import Path

import pytest
from lxml import html as lxml_html

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import v2_field_test_seed as seed  # noqa: E402
from tests.test_v2_credit58 import _approve, _line, _order  # noqa: E402
from tests.test_v2_credit60 import _pay_in_full  # noqa: E402
from tests.test_v2_fieldseed53 import _go, _signed_in  # noqa: E402
from tests.test_v2_net59 import _bill  # noqa: E402


def _dispose(out):
    from app import db

    with out["app"].app_context():
        db.session.remove()
        db.engine.dispose()


def _facts(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
                  ("organizations", "users", "clients", "projects", "service_work_orders", "quick_quotes", "customer_invoices",
                   "customer_payments", "change_orders")}
        numbers = sorted(r[0] for r in con.execute("SELECT number FROM service_work_orders"))
        quotes = sorted(r[0] for r in con.execute("SELECT number FROM quick_quotes"))
        trades = con.execute("SELECT COUNT(*) FROM organization_trade_profiles").fetchone()[0] if con.execute(
            "SELECT name FROM sqlite_master WHERE name='organization_trade_profiles'").fetchone() else None
        return counts, numbers, quotes, trades
    finally:
        con.close()


def test_a_used_four_trade_week_resets_to_exactly_what_a_first_build_gives_and_a_half_done_reset_is_retried_safely(tmp_path):
    path = str(tmp_path / "week.db")
    out = seed.build(path)
    first = _facts(path)
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        from app import db
        from app.models.accounting import CustomerInvoice
        from app.models.project import Project

        pid = out["gc_project_id"]
        o, _ = _signed_in(app, *seed.OFFICE)
        credit = _order(o, pid, "Credit trim")
        _line(o, credit.id, "Drop the trim", "credit", "500")
        _approve(o, credit.id)
        _bill(o, pid, out)
        inv = CustomerInvoice.query.filter_by(project_id=pid).one()
        _go(o, "post", f"/accounting/invoices/{inv.id}/sent", follow_redirects=True)
        _pay_in_full(o, inv)
        _go(o, "post", f"/projects/{pid}/close", data={**__import__("tests.service_forms", fromlist=["x"]).close_state(pid)}, follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(Project, pid).operating_state == "CLOSED"
        _dispose(out)
    finally:
        ctx.pop()
    used = _facts(path)
    assert used[0]["customer_invoices"] == 1 and used[0]["customer_payments"] == 1 and used[0]["change_orders"] == 1
    # a used seed file is still a seed file: it may be reset
    assert seed.check_resettable(path) == os.path.abspath(path)
    # a half-done earlier reset (a leftover write-ahead file) is refused, nothing removed; clearing it lets the retry through
    open(path + "-wal", "wb").write(b"x")
    with pytest.raises(seed.NotResettable):
        seed.check_resettable(path)
    assert os.path.exists(path)
    os.remove(path + "-wal")
    seed._reset(path)
    assert not os.path.exists(path)
    # a reset of a file that is already gone is refused plainly, not a crash
    with pytest.raises(seed.NotResettable):
        seed.check_resettable(path)
    # built again at the same path: exactly what the first build gave (same counts, same call and quote numbers, same trades)
    again = seed.build(path)
    _dispose(again)
    assert _facts(path) == first
    assert again["call"] == out["call"] and again["quote"] == out["quote"] and again["gc_proposal_id"] == out["gc_proposal_id"]
    # the new file has none of the old work: invoice numbering and money start again
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    assert con.execute("SELECT COUNT(*) FROM customer_invoices").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM change_orders").fetchone()[0] == 0
    con.close()
    # and a build onto a path that exists is refused, leaving that file as it was
    before = Path(path).read_bytes()
    with pytest.raises(SystemExit):
        seed.build(path)
    assert Path(path).read_bytes() == before


def test_a_file_that_now_holds_a_second_company_is_refused_for_reset_and_left_alone(tmp_path):
    from app import db
    from app.models.user import User, UserMembership
    from app.services import company_provisioning as cp
    from app.services import trade_profiles
    from app.services.instance_authority import set_instance_owner

    path = str(tmp_path / "two.db")
    out = seed.build(path)
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        org1 = db.session.get(__import__("app.models.project", fromlist=["Project"]).Project, out["gc_project_id"]).organization_id
        owner = User.query.filter_by(email=seed.OFFICE[0]).one()
        set_instance_owner(org1, UserMembership.query.filter_by(user_id=owner.id, organization_id=org1).one().id, owner)
        trade_profiles.seed_starter_profiles()
        from app.models.trade_profile import TradeProfile

        cp.provision_company(owner, legal_name="Other Builders Ltd (synthetic)", display_name="Other Builders", admin_name="Olga Admin",
                             admin_email="olga@example.invalid", trade_key=TradeProfile.query.order_by(TradeProfile.key).first().key)
        db.session.commit()
        _dispose(out)
    finally:
        ctx.pop()
    before = Path(path).read_bytes()
    with pytest.raises(seed.NotResettable) as why:
        seed.check_resettable(path)
    assert "companies" in str(why.value) or "sign-ins" in str(why.value)
    assert Path(path).read_bytes() == before and os.path.exists(path)
