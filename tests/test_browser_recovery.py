"""Recovery must respect HTTP semantics without echoing secrets or retrying a write."""
from flask import abort
from werkzeug.exceptions import ServiceUnavailable

from app import db
from tests.auth_fixtures import ensure_office_user, login_office_user
from tests.test_production_error_page import _app


def test_browser_recovery_preserves_protocol_and_never_redirects_a_write():
    app = _app()
    calls = []

    @app.get("/_fixture/<int:code>")
    def problem(code):
        abort(code, description="private diagnostic")

    @app.post("/_write")
    def write():
        calls.append(1)
        raise ServiceUnavailable(description="private diagnostic", retry_after=120)

    with app.app_context():
        db.create_all()
        ensure_office_user()
        db.session.commit()
    client = app.test_client()
    login_office_user(client)
    for code in (403, 404, 413, 415, 429, 503):
        response = client.get(f"/_fixture/{code}")
        assert response.status_code == code
        assert response.cache_control.no_store
        assert b"data-recovery" in response.data and b"private diagnostic" not in response.data
    wrong_method = client.get("/_write")
    assert wrong_method.status_code == 405 and "POST" in wrong_method.headers["Allow"]
    result = client.post("/_write", data={"comment": "private entry"}, follow_redirects=True)
    assert calls == [1] and result.status_code == 503 and not result.history
    assert result.headers["Retry-After"] == "120"
    assert b"Check the record before submitting again" in result.data
    assert b"private" not in result.data and b"<form" not in result.data
    data = client.get("/_fixture/403", headers={"Accept": "application/json"})
    assert data.status_code == 403 and data.is_json and "private" not in data.json["error"]
