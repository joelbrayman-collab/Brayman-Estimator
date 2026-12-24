"""V2 M1: the stored-object registry (document storage metadata). Tenant scoped; never touches the files themselves."""
import hashlib
import json
import re
from datetime import datetime
from typing import Optional

from app import db
from app.models.company_admin import STORAGE_BACKENDS, StoredObject

_SHA = re.compile(r"^[0-9a-f]{64}$")


class StoredObjectError(Exception):
    def __init__(self, code: str, message: Optional[str] = None):
        super().__init__(message or code)
        self.code = code


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def register(organization_id: str, *, storage_key: str, sha256: str, byte_size: int, storage_backend: str = "LOCAL_DISK",
             media_type: Optional[str] = None, source_table: Optional[str] = None,
             source_id: Optional[object] = None) -> StoredObject:
    """Record a file already stored. Registering the same location twice returns the first record, but only for the same
    company and checksum (a different company or different bytes at the same key is a conflict, never a silent overwrite)."""
    if storage_backend not in STORAGE_BACKENDS:
        raise StoredObjectError("UNKNOWN_BACKEND")
    storage_key = (storage_key or "").strip()
    if not storage_key or ".." in storage_key.split("/") or storage_key.startswith("/"):
        raise StoredObjectError("BAD_KEY", "A storage key is a relative path with no '..'.")
    sha256 = (sha256 or "").lower()
    if not _SHA.match(sha256):
        raise StoredObjectError("BAD_CHECKSUM")
    if byte_size is None or byte_size < 0:
        raise StoredObjectError("BAD_SIZE")
    existing = StoredObject.query.filter_by(storage_backend=storage_backend, storage_key=storage_key).first()
    if existing is not None:
        if existing.organization_id != organization_id or existing.sha256 != sha256:
            raise StoredObjectError("LOCATION_CONFLICT")
        return existing
    obj = StoredObject(organization_id=organization_id, storage_backend=storage_backend, storage_key=storage_key,
                       sha256=sha256, byte_size=int(byte_size), media_type=media_type, source_table=source_table,
                       source_id=None if source_id is None else str(source_id))
    db.session.add(obj)
    db.session.flush()
    return obj


def get_for_org(organization_id: str, object_id: int) -> StoredObject:
    obj = db.session.get(StoredObject, object_id)
    if obj is None or obj.organization_id != organization_id:
        raise StoredObjectError("UNKNOWN_OBJECT")  # same answer for "missing" and "another company's"
    return obj


def for_source(organization_id: str, source_table: str, source_id: object):
    return (StoredObject.query.filter_by(organization_id=organization_id, source_table=source_table,
                                         source_id=str(source_id)).order_by(StoredObject.id.asc()).all())


def verify(organization_id: str, object_id: int, data: bytes, *, now: Optional[datetime] = None) -> bool:
    """Compare bytes read from the store with the recorded checksum and size. Stamps verified_at only on a match."""
    obj = get_for_org(organization_id, object_id)
    ok = len(data) == obj.byte_size and sha256_hex(data) == obj.sha256
    if ok:
        obj.verified_at = now or datetime.utcnow()
        db.session.flush()
    return ok


def relocate(organization_id: str, object_id: int, *, new_backend: str, new_key: str, copied_bytes: bytes) -> StoredObject:
    """Point the record at a new location, but only once the bytes read back from that new location match the checksum.
    The previous location is kept in the history; the old file is left where it is (removal is a separate, deliberate step)."""
    obj = get_for_org(organization_id, object_id)
    if new_backend not in STORAGE_BACKENDS:
        raise StoredObjectError("UNKNOWN_BACKEND")
    if len(copied_bytes) != obj.byte_size or sha256_hex(copied_bytes) != obj.sha256:
        raise StoredObjectError("COPY_MISMATCH", "The copy does not match the recorded checksum; nothing was changed.")
    if StoredObject.query.filter(StoredObject.storage_backend == new_backend, StoredObject.storage_key == new_key,
                                 StoredObject.id != obj.id).first():
        raise StoredObjectError("LOCATION_CONFLICT")
    history = json.loads(obj.relocated_from_json or "[]")
    history.append({"backend": obj.storage_backend, "key": obj.storage_key})
    obj.relocated_from_json = json.dumps(history)
    obj.storage_backend, obj.storage_key = new_backend, new_key
    obj.verified_at = datetime.utcnow()
    db.session.flush()
    return obj
