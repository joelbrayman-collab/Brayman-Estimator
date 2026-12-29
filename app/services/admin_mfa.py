"""V2 M1: administrator two-factor authentication (RFC 6238 TOTP, standard library only).

Enrolment is two steps (begin, then confirm with a valid code); the secret is sealed at rest; a code can be used once
(no replay within its step); five wrong codes lock verification for 15 minutes; ten single-use recovery codes are made at
confirmation, shown once and stored only as hashes. Nothing here changes who can sign in: enforcing it at sign-in for
platform and company administrators is a separate, later wiring step, so this package alone changes no behaviour.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timedelta
from typing import List, Optional
from urllib.parse import quote

from werkzeug.security import check_password_hash, generate_password_hash

from app import db
from app.models.admin_mfa import UserRecoveryCode, UserTotpCredential
from app.services import secret_box

STEP_SECONDS = 30
DIGITS = 6
WINDOW = 1  # accept the previous, current and next step (clock drift)
MAX_FAILURES = 5
LOCK_MINUTES = 15
RECOVERY_CODE_COUNT = 10


class MfaError(Exception):
    def __init__(self, code: str, message: Optional[str] = None):
        super().__init__(message or code)
        self.code = code


def _hotp(secret: bytes, counter: int, digits: int = DIGITS) -> str:
    digest = hmac.new(secret, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(number).zfill(digits)


def totp_at(secret: bytes, at: float, digits: int = DIGITS) -> str:
    return _hotp(secret, int(at // STEP_SECONDS), digits)


def new_secret_b32() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _decode(secret_b32: str) -> bytes:
    return base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))


def provisioning_uri(secret_b32: str, account: str, issuer: str = "CalibraytAI") -> str:
    return (f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret_b32}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}")


def _credential(user_id: int) -> Optional[UserTotpCredential]:
    return UserTotpCredential.query.filter_by(user_id=user_id).first()


def is_enrolled(user_id: int) -> bool:
    cred = _credential(user_id)
    return bool(cred and cred.confirmed_at)


def begin_enrollment(user_id: int, account: str) -> dict:
    """Start (or restart, while unconfirmed) enrolment. Refuses if the user already has a confirmed authenticator."""
    if not secret_box.key_present():
        raise MfaError("SERVER_KEY_MISSING", "The server's encryption key is not set; two-factor cannot be enrolled.")
    cred = _credential(user_id)
    if cred is not None and cred.confirmed_at:
        raise MfaError("ALREADY_ENROLLED")
    secret = new_secret_b32()
    sealed = secret_box.seal(secret)
    if cred is None:
        cred = UserTotpCredential(user_id=user_id, secret_sealed=sealed)
        db.session.add(cred)
    else:
        cred.secret_sealed = sealed
        cred.failed_count = 0
        cred.locked_until = None
    db.session.flush()
    return {"secret": secret, "uri": provisioning_uri(secret, account)}


def pending_setup(user_id: int, account: str) -> Optional[dict]:
    """The setup key of an enrolment that was started but not confirmed (so a mistyped code does not change it)."""
    cred = _credential(user_id)
    if cred is None or cred.confirmed_at:
        return None
    secret = secret_box.open_sealed(cred.secret_sealed)
    return {"secret": secret, "uri": provisioning_uri(secret, account)}


def _check_code(cred: UserTotpCredential, code: str, now: float) -> Optional[int]:
    secret = _decode(secret_box.open_sealed(cred.secret_sealed))
    code = (code or "").strip().replace(" ", "")
    if not (code.isdigit() and len(code) == DIGITS):
        return None
    current = int(now // STEP_SECONDS)
    for step in range(current - WINDOW, current + WINDOW + 1):
        if hmac.compare_digest(_hotp(secret, step), code):
            return step
    return None


def _locked(cred: UserTotpCredential, now: float) -> bool:
    return bool(cred.locked_until and datetime.utcfromtimestamp(now) < cred.locked_until)


def _fail(cred: UserTotpCredential, now: float) -> None:
    cred.failed_count = (cred.failed_count or 0) + 1
    if cred.failed_count >= MAX_FAILURES:
        cred.locked_until = datetime.utcfromtimestamp(now) + timedelta(minutes=LOCK_MINUTES)
        cred.failed_count = 0
    db.session.flush()


def confirm_enrollment(user_id: int, code: str, *, now: Optional[float] = None) -> List[str]:
    """Prove the authenticator works. Returns the ten recovery codes (shown once, then only hashes remain)."""
    now = time.time() if now is None else now
    cred = _credential(user_id)
    if cred is None:
        raise MfaError("NOT_STARTED")
    if cred.confirmed_at:
        raise MfaError("ALREADY_ENROLLED")
    if _locked(cred, now):
        raise MfaError("LOCKED")
    step = _check_code(cred, code, now)
    if step is None:
        _fail(cred, now)
        raise MfaError("BAD_CODE")
    cred.confirmed_at = datetime.utcfromtimestamp(now)
    cred.last_used_step = step
    cred.failed_count = 0
    UserRecoveryCode.query.filter_by(user_id=user_id).delete()
    codes = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(RECOVERY_CODE_COUNT)]
    # Some supported Python builds omit scrypt. Keep Werkzeug defaults where
    # available and otherwise use the application password hashing policy.
    from app.services.auth import hash_password

    hash_code = generate_password_hash if hasattr(hashlib, "scrypt") else hash_password
    for c in codes:
        db.session.add(UserRecoveryCode(user_id=user_id, code_hash=hash_code(c)))
    db.session.flush()
    return codes


def verify(user_id: int, code: str, *, now: Optional[float] = None) -> bool:
    """True for a fresh valid authenticator code, or an unused recovery code (which is then spent)."""
    now = time.time() if now is None else now
    cred = _credential(user_id)
    if cred is None or not cred.confirmed_at:
        raise MfaError("NOT_ENROLLED")
    if _locked(cred, now):
        raise MfaError("LOCKED")
    step = _check_code(cred, code, now)
    if step is not None:
        if cred.last_used_step is not None and step <= cred.last_used_step:
            _fail(cred, now)  # the same code twice, or an older one: refused
            return False
        cred.last_used_step = step
        cred.failed_count = 0
        db.session.flush()
        return True
    plain = (code or "").strip().lower()
    for rc in UserRecoveryCode.query.filter_by(user_id=user_id, used_at=None).all():
        if check_password_hash(rc.code_hash, plain):
            rc.used_at = datetime.utcfromtimestamp(now)
            cred.failed_count = 0
            db.session.flush()
            return True
    _fail(cred, now)
    return False


def remaining_recovery_codes(user_id: int) -> int:
    return UserRecoveryCode.query.filter_by(user_id=user_id, used_at=None).count()


def reset(user_id: int) -> None:
    """Remove a user's authenticator and recovery codes (an administrator-initiated reset; they must enrol again)."""
    UserRecoveryCode.query.filter_by(user_id=user_id).delete()
    UserTotpCredential.query.filter_by(user_id=user_id).delete()
    db.session.flush()
