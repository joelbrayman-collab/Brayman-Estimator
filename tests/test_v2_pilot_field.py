"""Synthetic training surface. No shared package or provider required."""
from tests.test_v2_field_week_from_seed import week  # noqa: F401
from app import db
from app.models.pilot import PilotSession, PilotMessage, PilotUsage
from lxml import html


def test_chat(week):
    _, _, app, office, tech, public = week
    page = office.get('/pilot/')
    assert page.status_code == 200 and 'no-store' in page.headers['Cache-Control']
    token = html.fromstring(page.data).xpath('//meta[@name="csrf-token"]/@content')[0]
    headers = {'X-CSRFToken': token}
    def send(payload):
        return office.post('/pilot/messages', json=payload, headers=headers)
    for bad in [[], {'question': ' '}, {'question': 'x' * 1001}, {'question': 'test', 'organization_id': 'other'}]:
        assert send(bad).status_code == 400
    app.config['WTF_CSRF_ENABLED'] = True
    assert office.post('/pilot/messages', json={'question': 'invoices'}).status_code == 400
    first = send({'question': 'Show service calls'})
    assert first.status_code == 200 and first.json['text']
    sid = first.json['session']
    assert send({'question': 'List quick quotes', 'session': sid}).json['session'] == sid
    path = '/pilot/sessions/' + sid
    assert [m['role'] for m in office.get(path).json] == ['user', 'assistant'] * 2
    assert office.get('/pilot/sessions').json[0]['id'] == sid
    for other in [tech, public]:
        assert other.get(path).status_code in (302, 401, 403, 404)
        assert other.get('/pilot/').status_code in (302, 401, 403, 404)
    row = db.session.get(PilotSession, sid)
    for key in ['scope_id', 'user_id']:
        original = getattr(row, key)
        setattr(row, key, 'different')
        db.session.commit()
        assert office.get(path).status_code == 404
        assert send({'session': sid, 'question': 'test'}).status_code == 404
        assert office.get('/pilot/sessions').json == []
        setattr(row, key, original)
        db.session.commit()
    assert PilotMessage.query.count() == 4 and PilotUsage.query.count() == 0


def test_migration_adds_four_tables_touches_nothing_and_round_trips(tmp_path):
    import os
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from app import create_app
    db_path = tmp_path / "m.db"
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///%s" % db_path})
    cfg = Config("migrations/alembic.ini" if os.path.exists("migrations/alembic.ini") else "alembic.ini")
    cfg.set_main_option("script_location", "migrations")
    cfg.set_main_option("sqlalchemy.url", "sqlite:///%s" % db_path)
    with application.app_context():
        assert ScriptDirectory.from_config(cfg).get_heads() == ["aa56d4fe9031"]
        command.upgrade(cfg, "s8e1f4a7b0d2")
        engine = sa.create_engine("sqlite:///%s" % db_path)
        before = set(sa.inspect(engine).get_table_names())
        command.upgrade(cfg, "aa56d4fe9031")
        assert set(sa.inspect(engine).get_table_names()) - before == {"pilot_sessions", "pilot_messages",
                                                                       "pilot_tool_calls", "pilot_usage"}
        command.downgrade(cfg, "s8e1f4a7b0d2")
        assert set(sa.inspect(engine).get_table_names()) == before
