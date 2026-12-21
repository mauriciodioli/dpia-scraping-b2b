"""Regression for operation 36 against Bot421's normalized publication schema.

This fixture deliberately has no publicacion.ambito or publicacion.idioma.
No Agents, HeyGen, credits, or external database is used.
"""
from unittest.mock import patch

from flask import Flask
from sqlalchemy import text

from services.agent_configuration import AgentConfigurationStore
from services.query_preparation import PreparationError
from utils.db import db
from utils.db_session import get_db_session


def _sqlite_app():
    """App mínima ligada a SQLite en memoria; el gestor autorizado administra las escrituras."""
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite://', SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    return app


def _database():
    """Debe llamarse dentro de un app_context de _sqlite_app()."""
    with get_db_session() as session:
        conn = session.connection()
        conn.exec_driver_sql('CREATE TABLE publicacion (id INTEGER PRIMARY KEY, user_id INTEGER)')
        conn.exec_driver_sql('CREATE TABLE idiomas (id INTEGER PRIMARY KEY, codigo TEXT)')
        conn.exec_driver_sql('CREATE TABLE publicacion_idioma (publicacion_id INTEGER, idioma_id INTEGER)')
        conn.execute(text('INSERT INTO publicacion VALUES (1521, 22), (1522, 33)'))
        conn.execute(text("INSERT INTO idiomas VALUES (1, 'es'), (2, 'en')"))
        conn.execute(text('INSERT INTO publicacion_idioma VALUES (1521, 1), (1522, 2)'))
    return db.engine


def test_operation36_reads_normalized_language_without_legacy_columns():
    app = _sqlite_app()
    with app.app_context():
        engine = _database()
        store = AgentConfigurationStore()

        class StopBeforeCreatingTasks(Exception):
            pass

        # Assert the language used to seed the child task, without writing any records.
        class ExistingAgent:
            def __getitem__(self, key):
                return {'id': 42, 'configuracion': {}}[key]

        with patch.object(store, '_engine', return_value=engine), \
             patch.object(store, '_user') as user, \
             patch.object(store, '_existing', return_value=ExistingAgent()), \
             patch('services.agent_configuration.datetime') as now:
            import sqlalchemy
            captured = []
            original_execute = engine.dialect.do_execute

            def inspect_execution(cursor, statement, params, context=None):
                captured.append(statement)
                if 'agente_tareas' in statement:
                    raise StopBeforeCreatingTasks()
                return original_execute(cursor, statement, params, context)

            with patch.object(engine.dialect, 'do_execute', side_effect=inspect_execution):
                try:
                    store.prepare_publication_video(22, 1521)
                except (StopBeforeCreatingTasks, sqlalchemy.exc.StatementError):
                    pass
            user.assert_called_once()
            assert any('FROM publicacion' in sql and 'publicacion.ambito' not in sql for sql in captured)
            assert any('publicacion_idioma' in sql and 'idiomas' in sql for sql in captured)


def test_wrong_owner_is_rejected_before_task_access():
    app = _sqlite_app()
    with app.app_context():
        engine = _database()
        store = AgentConfigurationStore()
        with patch.object(store, '_engine', return_value=engine), \
             patch.object(store, '_user'), patch.object(store, '_existing') as existing:
            try:
                store.prepare_publication_video(33, 1521)
            except PreparationError as error:
                assert error.status == 404
            else:
                raise AssertionError('Expected owner-scoped rejection')
            existing.assert_not_called()
