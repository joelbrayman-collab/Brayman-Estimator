"""V2 M1: scoped settings. A company override never changes the platform default or any other company."""
import json
from typing import Any, Optional

from app import db
from app.models.company_admin import SCOPE_COMPANY, SCOPE_COMPANY_TRADE, SCOPE_PLATFORM, ScopedSetting


# Safe platform defaults may be inherited by every company. Confidential company configuration may not: it resolves only
# from that company's own values and is never taken from the platform or from any other company. Credentials and other
# secrets are not stored here at all (they belong in the sealed secret store, app.services.secret_box).
CONFIDENTIAL_PREFIXES = ("finance.", "financial.", "banking.", "tax.", "email.recipients", "notification.recipients",
                         "recipients.", "confidential.")
SECRET_PREFIXES = ("credentials.", "credential.", "secret.", "secrets.", "password.", "api_key.", "token.")


def is_confidential(key: str) -> bool:
    return (key or "").strip().lower().startswith(CONFIDENTIAL_PREFIXES)


def is_secret(key: str) -> bool:
    return (key or "").strip().lower().startswith(SECRET_PREFIXES)


class ScopedSettingError(Exception):
    def __init__(self, code: str, message: Optional[str] = None):
        super().__init__(message or code)
        self.code = code


def _ref(scope_type: str, organization_id: Optional[str], trade_key: Optional[str]) -> str:
    if scope_type == SCOPE_PLATFORM:
        return "-"
    if not organization_id:
        raise ScopedSettingError("COMPANY_REQUIRED")
    if scope_type == SCOPE_COMPANY:
        return organization_id
    if scope_type == SCOPE_COMPANY_TRADE:
        if not trade_key:
            raise ScopedSettingError("TRADE_REQUIRED")
        return f"{organization_id}|{trade_key}"
    raise ScopedSettingError("UNKNOWN_SCOPE")


def set_setting(key: str, value: Any, *, scope_type: str, organization_id: Optional[str] = None,
                trade_key: Optional[str] = None, user_id: Optional[int] = None) -> ScopedSetting:
    key = (key or "").strip()
    if not key:
        raise ScopedSettingError("KEY_REQUIRED")
    if is_secret(key):
        raise ScopedSettingError("SECRET_NOT_STORED_HERE", "Credentials and secrets are not kept in settings.")
    if is_confidential(key) and scope_type == SCOPE_PLATFORM:
        raise ScopedSettingError("CONFIDENTIAL_NOT_PLATFORM", "Confidential settings belong to one company, never the platform.")
    ref = _ref(scope_type, organization_id, trade_key)
    encoded = json.dumps(value, sort_keys=True)
    row = ScopedSetting.query.filter_by(setting_key=key, scope_type=scope_type, scope_ref=ref).first()
    if row is None:
        row = ScopedSetting(setting_key=key, scope_type=scope_type, scope_ref=ref,
                            organization_id=None if scope_type == SCOPE_PLATFORM else organization_id,
                            trade_key=trade_key if scope_type == SCOPE_COMPANY_TRADE else None, value_json=encoded)
        db.session.add(row)
    row.value_json = encoded
    row.updated_by_user_id = user_id
    db.session.flush()
    return row


def clear_setting(key: str, *, scope_type: str, organization_id: Optional[str] = None,
                  trade_key: Optional[str] = None) -> bool:
    """Remove one override so the next scope up applies again. Returns whether a value was removed."""
    ref = _ref(scope_type, organization_id, trade_key)
    row = ScopedSetting.query.filter_by(setting_key=key, scope_type=scope_type, scope_ref=ref).first()
    if row is None:
        return False
    db.session.delete(row)
    db.session.flush()
    return True


def get_setting(key: str, organization_id: Optional[str] = None, trade_key: Optional[str] = None,
                default: Any = None) -> Any:
    """Most specific value for this company (and trade), else the platform value, else ``default``."""
    refs = []
    if organization_id and trade_key:
        refs.append((SCOPE_COMPANY_TRADE, f"{organization_id}|{trade_key}"))
    if organization_id:
        refs.append((SCOPE_COMPANY, organization_id))
    if not is_confidential(key):
        refs.append((SCOPE_PLATFORM, "-"))  # confidential values never fall back to a platform value
    for scope_type, ref in refs:
        row = ScopedSetting.query.filter_by(setting_key=key, scope_type=scope_type, scope_ref=ref).first()
        if row is not None:
            return json.loads(row.value_json)
    return default


def effective_source(key: str, organization_id: Optional[str] = None, trade_key: Optional[str] = None) -> Optional[str]:
    """Which scope a value comes from ('COMPANY_TRADE', 'COMPANY', 'PLATFORM') or None, for the settings screen."""
    platform_ref = None if is_confidential(key) else "-"
    for scope_type, ref in ((SCOPE_COMPANY_TRADE, f"{organization_id}|{trade_key}" if organization_id and trade_key else None),
                            (SCOPE_COMPANY, organization_id), (SCOPE_PLATFORM, platform_ref)):
        if ref and ScopedSetting.query.filter_by(setting_key=key, scope_type=scope_type, scope_ref=ref).first():
            return scope_type
    return None
