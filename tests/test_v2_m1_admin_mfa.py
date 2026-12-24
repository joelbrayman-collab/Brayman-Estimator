"""V2 M1: administrator TOTP two-factor (RFC 6238), recovery codes, replay and lockout."""
import base64
import secrets

import pytest

from app import db
from tests.test_change_order_review_workflow import app  # noqa: F401  (shared app fixture)
from tests.auth_fixtures import ensure_office_user
from app.models.admin_mfa import UserRecoveryCode, UserTotpCredential
from app.services import admin_mfa as mfa


@pytest.fixture
def user(app):
    app.config["QBO_TOKEN_KEY"] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    return ensure_office_user()


T0 = 1_800_000_000.0


def _code(secret_b32, at):
    return mfa.totp_at(mfa._decode(secret_b32), at)


def test_rfc6238_reference_vectors():
    key = b"12345678901234567890"  # the RFC 6238 SHA-1 test secret
    assert mfa.totp_at(key, 59, digits=8) == "94287082"
    assert mfa.totp_at(key, 1111111109, digits=8) == "07081804"
    assert mfa.totp_at(key, 1234567890, digits=8) == "89005924"


def test_enrolment_confirms_with_a_real_code_and_gives_ten_one_time_recovery_codes(user):
    start = mfa.begin_enrollment(user.id, user.email)
    assert start["uri"].startswith("otpauth://totp/CalibraytAI:") and "secret=" + start["secret"] in start["uri"]
    assert not mfa.is_enrolled(user.id)
    with pytest.raises(mfa.MfaError) as e:
        mfa.verify(user.id, "123456", now=T0)
    assert e.value.code == "NOT_ENROLLED"
    codes = mfa.confirm_enrollment(user.id, _code(start["secret"], T0), now=T0)
    db.session.commit()
    assert mfa.is_enrolled(user.id) and len(codes) == 10 and len(set(codes)) == 10
    assert mfa.remaining_recovery_codes(user.id) == 10
    # only hashes are stored, and the secret is sealed, never in the clear
    assert all(codes[0] not in r.code_hash for r in UserRecoveryCode.query.all())
    assert start["secret"] not in UserTotpCredential.query.one().secret_sealed
    with pytest.raises(mfa.MfaError) as e:
        mfa.begin_enrollment(user.id, user.email)
    assert e.value.code == "ALREADY_ENROLLED"


def test_a_wrong_code_does_not_confirm_enrolment(user):
    start = mfa.begin_enrollment(user.id, user.email)
    with pytest.raises(mfa.MfaError) as e:
        mfa.confirm_enrollment(user.id, "000000", now=T0)
    assert e.value.code == "BAD_CODE" and not mfa.is_enrolled(user.id)


def test_codes_are_accepted_once_with_clock_drift_but_never_replayed(user):
    s = mfa.begin_enrollment(user.id, user.email)["secret"]
    mfa.confirm_enrollment(user.id, _code(s, T0), now=T0)
    later = T0 + 90
    assert mfa.verify(user.id, _code(s, later), now=later) is True
    assert mfa.verify(user.id, _code(s, later), now=later) is False  # same code again: replay
    drift = later + 30
    assert mfa.verify(user.id, _code(s, drift - 30 + 30), now=drift - 30) is True  # next step, within the window
    assert mfa.verify(user.id, _code(s, T0 + 600), now=later + 60) is False  # far outside the window
    assert mfa.verify(user.id, "12345", now=later + 70) is False and mfa.verify(user.id, "abcdef", now=later + 71) is False


def test_five_wrong_codes_lock_for_fifteen_minutes_then_recover(user):
    s = mfa.begin_enrollment(user.id, user.email)["secret"]
    mfa.confirm_enrollment(user.id, _code(s, T0), now=T0)
    for i in range(5):
        assert mfa.verify(user.id, "000000", now=T0 + 100 + i) is False
    with pytest.raises(mfa.MfaError) as e:
        mfa.verify(user.id, _code(s, T0 + 200), now=T0 + 200)  # even a right code is refused while locked
    assert e.value.code == "LOCKED"
    after = T0 + 100 + 4 + 15 * 60 + 60
    assert mfa.verify(user.id, _code(s, after), now=after) is True


def test_a_recovery_code_works_once_only(user):
    s = mfa.begin_enrollment(user.id, user.email)["secret"]
    codes = mfa.confirm_enrollment(user.id, _code(s, T0), now=T0)
    assert mfa.verify(user.id, codes[3], now=T0 + 100) is True
    assert mfa.remaining_recovery_codes(user.id) == 9
    assert mfa.verify(user.id, codes[3], now=T0 + 101) is False
    assert mfa.verify(user.id, codes[4].upper(), now=T0 + 102) is True


def test_reset_removes_everything_and_requires_a_new_enrolment(user):
    s = mfa.begin_enrollment(user.id, user.email)["secret"]
    mfa.confirm_enrollment(user.id, _code(s, T0), now=T0)
    mfa.reset(user.id)
    assert not mfa.is_enrolled(user.id) and mfa.remaining_recovery_codes(user.id) == 0
    assert UserTotpCredential.query.count() == 0
    assert mfa.begin_enrollment(user.id, user.email)["secret"] != s


def test_enrolment_refuses_when_the_server_key_is_missing(app):
    app.config["QBO_TOKEN_KEY"] = ""
    import os
    os.environ.pop("QBO_TOKEN_KEY", None)
    u = ensure_office_user()
    with pytest.raises(mfa.MfaError) as e:
        mfa.begin_enrollment(u.id, u.email)
    assert e.value.code == "SERVER_KEY_MISSING"
