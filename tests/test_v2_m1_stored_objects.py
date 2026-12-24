"""V2 M1: stored-object registry (document storage metadata)."""
import pytest

from app import db
from tests.test_change_order_review_workflow import app  # noqa: F401  (shared app fixture)
from app.models.organization import Organization
from app.services import stored_objects as so

DATA = b"%PDF-1.4 hello"


@pytest.fixture
def orgs(app):
    for oid in ("ORG-O1", "ORG-O2"):
        if db.session.get(Organization, oid) is None:
            db.session.add(Organization(id=oid, legal_name=oid, display_name=oid))
    db.session.commit()
    return "ORG-O1", "ORG-O2"


def _reg(org, key="signing/a.pdf", data=DATA, **kw):
    return so.register(org, storage_key=key, sha256=so.sha256_hex(data), byte_size=len(data), media_type="application/pdf", **kw)


def test_register_is_idempotent_and_finds_by_source(orgs):
    a, _ = orgs
    first = _reg(a, source_table="signing_frozen_artifacts", source_id=7)
    again = _reg(a, source_table="signing_frozen_artifacts", source_id=7)
    assert first.id == again.id
    assert [o.id for o in so.for_source(a, "signing_frozen_artifacts", 7)] == [first.id]


def test_a_location_cannot_be_claimed_twice_by_another_company_or_with_other_bytes(orgs):
    a, b = orgs
    _reg(a)
    with pytest.raises(so.StoredObjectError) as e:
        _reg(b)
    assert e.value.code == "LOCATION_CONFLICT"
    with pytest.raises(so.StoredObjectError) as e:
        _reg(a, data=b"different")
    assert e.value.code == "LOCATION_CONFLICT"


def test_another_company_cannot_read_the_record(orgs):
    a, b = orgs
    obj = _reg(a)
    assert so.get_for_org(a, obj.id).id == obj.id
    with pytest.raises(so.StoredObjectError) as e:
        so.get_for_org(b, obj.id)
    assert e.value.code == "UNKNOWN_OBJECT"
    assert so.for_source(b, "signing_frozen_artifacts", 7) == []


def test_bad_input_is_refused(orgs):
    a, _ = orgs
    for kwargs, code in (
        (dict(storage_key="../etc/passwd"), "BAD_KEY"), (dict(storage_key="/abs/path"), "BAD_KEY"),
        (dict(storage_key="  "), "BAD_KEY"), (dict(sha256="xyz"), "BAD_CHECKSUM"),
        (dict(byte_size=-1), "BAD_SIZE"), (dict(storage_backend="FTP"), "UNKNOWN_BACKEND"),
    ):
        args = dict(storage_key="k.pdf", sha256=so.sha256_hex(DATA), byte_size=len(DATA))
        args.update(kwargs)
        with pytest.raises(so.StoredObjectError) as e:
            so.register(a, **args)
        assert e.value.code == code


def test_verify_stamps_only_on_a_match(orgs):
    a, _ = orgs
    obj = _reg(a)
    assert so.verify(a, obj.id, DATA + b"x") is False and obj.verified_at is None
    assert so.verify(a, obj.id, DATA) is True and obj.verified_at is not None


def test_relocation_needs_a_matching_copy_and_keeps_history(orgs):
    a, _ = orgs
    obj = _reg(a)
    with pytest.raises(so.StoredObjectError) as e:
        so.relocate(a, obj.id, new_backend="OBJECT_STORE", new_key="bucket/a.pdf", copied_bytes=b"corrupt")
    assert e.value.code == "COPY_MISMATCH" and obj.storage_backend == "LOCAL_DISK"
    moved = so.relocate(a, obj.id, new_backend="OBJECT_STORE", new_key="bucket/a.pdf", copied_bytes=DATA)
    assert (moved.storage_backend, moved.storage_key) == ("OBJECT_STORE", "bucket/a.pdf")
    import json
    assert json.loads(moved.relocated_from_json) == [{"backend": "LOCAL_DISK", "key": "signing/a.pdf"}]
    other = _reg(a, key="signing/b.pdf", data=b"other")
    with pytest.raises(so.StoredObjectError) as e:
        so.relocate(a, other.id, new_backend="OBJECT_STORE", new_key="bucket/a.pdf", copied_bytes=b"other")
    assert e.value.code == "LOCATION_CONFLICT"
