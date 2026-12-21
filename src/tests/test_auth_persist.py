from unittest import mock

import pytest
from flask import Flask
from sqlalchemy.exc import OperationalError

import services.auth_service as auth
from model.usuario import Usuario
from utils.db import db

INFO = {'email': 'persona@gmail.com', 'sub': 'google-sub-1', 'email_verified': True}


@pytest.fixture()
def app(tmp_path):
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///' + str(tmp_path / 'auth.sqlite'))
    db.init_app(app)
    with app.app_context():
        Usuario.__table__.create(db.engine)
        yield app
        db.session.remove()
        db.engine.dispose()


def dropped_connection():
    error = OperationalError('SELECT 1', {}, Exception('MySQL server has gone away'))
    error.connection_invalidated = True
    return error


def test_retries_once_when_mysql_dropped_the_connection(app):
    real = auth._google_user
    calls = []

    def flaky(info):
        calls.append(1)
        if len(calls) == 1:
            raise dropped_connection()
        return real(info)

    with mock.patch.object(auth, '_google_user', side_effect=flaky):
        user = auth.persist_google_user(INFO)
    assert user.correo_electronico == 'persona@gmail.com' and len(calls) == 2


def test_reports_storage_error_after_second_failure(app, caplog):
    with mock.patch.object(auth, '_google_user', side_effect=lambda info: (_ for _ in ()).throw(dropped_connection())):
        with pytest.raises(auth.AuthError) as exc:
            auth.persist_google_user(INFO)
    assert exc.value.status_code == 503
    assert 'OperationalError' in caplog.text or 'Exception' in caplog.text
    assert 'persona@gmail.com' not in caplog.text


def test_new_google_user_is_saved(app):
    user = auth.persist_google_user(INFO)
    assert user.id and user.auth_provider == 'google' and user.google_id == 'google-sub-1'
