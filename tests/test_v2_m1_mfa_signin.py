"""V2-101: two-factor sign-in for administrators (enrolment screen, code step, recovery code, gate). Synthetic data."""
import base64
import secrets

import pytest

from app import db
from app.models.organization import Organization
from app.models.user import UserMembership
from app.services import admin_mfa as mfa
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD, ensure_office_user
from tests.test_change_order_review_workflow import app, client  # noqa: F401  (shared fixtures)

pytestmark = pytest.mark.no_office_auth


def _csrf(client, path="/login"):
    return None  # CSRF is disabled in the test app


@pytest.fixture
def admin(app, monkeypatch):
    app.config["QBO_TOKEN_KEY"] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    monkeypatch.setenv("V2_ENFORCE_ADMIN_MFA", "1")
    with app.app_context():
        user = ensure_office_user()
        m = UserMembership.query.filter_by(user_id=user.id, organization_id=ORG).first()
        db.session.get(Organization, ORG).instance_owner_membership_id = m.id
        db.session.commit()
        return user.id


def _sign_in(client):
    return client.post("/login", data={"email": DEFAULT_OFFICE_EMAIL, "password": DEFAULT_OFFICE_PASSWORD})


def test_flag_off_changes_nothing(app, client, monkeypatch):
    monkeypatch.delenv("V2_ENFORCE_ADMIN_MFA", raising=False)
    with app.app_context():
        ensure_office_user()
    r = _sign_in(client)
    assert r.status_code == 302 and "/login/code" not in r.headers["Location"] and "two-factor" not in r.headers["Location"]


def test_unenrolled_admin_is_held_at_enrolment_until_confirmed(app, client, admin):
    r = _sign_in(client)
    assert r.headers["Location"].endswith("/account/security/two-factor")
    assert client.get("/").headers["Location"].endswith("/account/security/two-factor")  # nothing else opens
    page = client.get("/account/security/two-factor")
    assert page.status_code == 200 and b"data-mfa-secret" in page.data
    with app.app_context():
        secret = db.session.query(mfa.UserTotpCredential).filter_by(user_id=admin).one()
        plain = mfa.secret_box.open_sealed(secret.secret_sealed)
    bad = client.post("/account/security/two-factor", data={"code": "000000"})
    assert b"did not work" in bad.data
    done = client.post("/account/security/two-factor", data={"code": mfa.totp_at(mfa._decode(plain), __import__("time").time())})
    assert done.status_code == 200 and done.data.count(b"<code>") == mfa.RECOVERY_CODE_COUNT
    assert client.get("/").status_code == 200  # enrolling proves the second factor for this session


def _enrol(app, admin):
    with app.app_context():
        start = mfa.begin_enrollment(admin, "a@example.com")
        mfa.confirm_enrollment(admin, mfa.totp_at(mfa._decode(start["secret"]), __import__("time").time()))
        db.session.commit()
        return start["secret"]


def test_enrolled_admin_needs_a_fresh_code_and_cannot_skip_the_step(app, client, admin):
    secret = _enrol(app, admin)
    r = _sign_in(client)
    assert "/login/code" in r.headers["Location"]
    assert "/login/code" in client.get("/").headers["Location"]  # signed in by password only is not enough
    challenge = client.get("/login/code")
    assert b'inputmode="text"' in challenge.data  # Recovery codes contain letters and hyphens.
    assert b"did not work" in client.post("/login/code", data={"code": "123456"}).data
    import time
    # the enrolment code was just used, so the next valid step is one window later
    with app.app_context():
        cred = db.session.query(mfa.UserTotpCredential).filter_by(user_id=admin).one()
        cred.last_used_step = 0
        db.session.commit()
    ok = client.post("/login/code", data={"code": mfa.totp_at(mfa._decode(secret), time.time())})
    assert ok.status_code == 302
    assert client.get("/").status_code == 200


def test_recovery_code_works_once_and_lockout_after_repeated_failures(app, client, admin):
    with app.app_context():
        start = mfa.begin_enrollment(admin, "a@example.com")
        import time
        codes = mfa.confirm_enrollment(admin, mfa.totp_at(mfa._decode(start["secret"]), time.time()))
        db.session.commit()
    _sign_in(client)
    assert client.post("/login/code", data={"code": codes[0]}).status_code == 302
    client.post("/logout")
    _sign_in(client)
    assert b"did not work" in client.post("/login/code", data={"code": codes[0]}).data  # spent
    for _ in range(mfa.MAX_FAILURES):
        client.post("/login/code", data={"code": "111111"})
    locked = client.post("/login/code", data={"code": codes[1]})
    assert locked.status_code == 429 and b"Wait 15 minutes" in locked.data


def test_non_administrator_is_not_asked(app, client, monkeypatch):
    monkeypatch.setenv("V2_ENFORCE_ADMIN_MFA", "1")
    with app.app_context():
        ensure_office_user()
    r = _sign_in(client)
    assert "/login/code" not in r.headers["Location"] and "two-factor" not in r.headers["Location"]
    assert client.get("/").status_code == 200


@pytest.mark.parametrize("portal", ["useful-calculators", "site-plans"])
def test_phone_sign_out_ends_second_factor_session(app, client, admin, portal):
    from app.services.mfa_enforcement import SESSION_OK, SESSION_PENDING

    with app.app_context():
        start = mfa.begin_enrollment(admin, "a@example.com")
        codes = mfa.confirm_enrollment(admin, mfa.totp_at(mfa._decode(start["secret"]), __import__("time").time()))
        db.session.commit()
    _sign_in(client)
    assert client.post("/login/code", data={"code": codes[0]}).status_code == 302
    with client.session_transaction() as state:
        assert state.get(SESSION_OK) == admin
    assert client.post(f"/{portal}/sign-out").status_code == 302
    with client.session_transaction() as state:
        assert SESSION_OK not in state and SESSION_PENDING not in state
    response = client.post(f"/{portal}/sign-in", data={
        "email": DEFAULT_OFFICE_EMAIL, "password": DEFAULT_OFFICE_PASSWORD,
    }, follow_redirects=True)
    assert response.request.path == "/login/code"
