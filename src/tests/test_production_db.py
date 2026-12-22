"""Regression tests: isolated SQLite and fake integrations; no production access."""
import runpy
from pathlib import Path
from unittest.mock import Mock

import pytest
from flask import Flask
from pymysql.err import OperationalError as MySQLError
from sqlalchemy.exc import OperationalError

from model.usuario import Usuario
from model.codigoPostal import GeoPais, GeoCiudad, GeoCiudadCodigoPostal, CodigoPostal
from routes.catalog_routes import catalog_bp
from services import email_login, base44_images
from services.scraping_quota import MySQLScrapingQuota, operaciones
from utils.db import db
from utils.db_session import get_db_session
from utils.db_diagnostics import db_failure_details


@pytest.mark.parametrize('environment,debug,expected', [
    (None, None, False), ('production', '1', False), ('production', '0', False),
    ('development', '1', True), ('development', None, False),
])
def test_config_is_safe_and_preserves_mysql_credentials(monkeypatch, environment, debug, expected):
    for suffix in ('', '_PRODUCCION'):
        for name, value in {'USER':'acct@test', 'PASSWORD':'p@ss:/?#%', 'HOST':'localhost', 'PORT':'3306'}.items():
            monkeypatch.setenv('MYSQL_'+name+suffix, value)
    monkeypatch.setenv('MYSQL_DATABASE', 'test')
    for key, value in [('FLASK_ENV', environment), ('FLASK_DEBUG', debug)]:
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    config = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'config.py'))
    url = config['SQLALCHEMY_DATABASE_URI']
    assert url.password == 'p@ss:/?#%' and url.username == 'acct@test'
    assert url.host == 'localhost' and url.database == 'test'
    assert config['DEBUG'] is expected


def simulated_error(code):
    return OperationalError('SELECT secret_sql', {'email':'sensitive@email.test'},
                            MySQLError(code, 'private driver text'))


@pytest.mark.parametrize('code', [1040, 1054, 1045, 2003])
def test_diagnostics_only_contain_safe_metadata(code):
    diagnostic = db_failure_details(simulated_error(code))
    assert f'mysql_errno={code}' in diagnostic
    assert 'OperationalError' in diagnostic
    assert 'secret_sql' not in diagnostic and 'private driver text' not in diagnostic
    assert 'sensitive@email.test' not in diagnostic


@pytest.fixture
def app(tmp_path):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY='test', SQLALCHEMY_DATABASE_URI='sqlite:///'+str(tmp_path/'db.sqlite'))
    db.init_app(app)
    app.register_blueprint(catalog_bp)
    app.add_url_rule('/email/start', view_func=email_login.start, methods=['POST'])
    app.add_url_rule('/email/verify', view_func=email_login.verify, methods=['POST'])
    with app.app_context():
        for table in (Usuario.__table__, GeoPais.__table__, GeoCiudad.__table__, CodigoPostal.__table__,
                      GeoCiudadCodigoPostal.__table__, operaciones):
            table.create(db.engine)
        with get_db_session() as s:
            s.add(Usuario(correo_electronico='a@example.com'))
            s.add_all([GeoPais(id=1,iso2='AR',nombre='Argentina'), GeoCiudad(id=1,pais_id=1,nombre='Córdoba'),
                       CodigoPostal(id=1,pais_id=1,codigoPostal='5000'),
                       GeoCiudadCodigoPostal(ciudad_id=1,codigo_postal_id=1,pais_id=1)])
        yield app
        db.engine.dispose()


def test_email_login_releases_connection_before_redis_and_smtp(app, monkeypatch):
    redis = Mock()
    redis.eval.return_value = 1
    redis.hget.return_value = b'1'
    def setup():
        assert db.engine.pool.checkedout() == 0
        return redis, b'test-secret', 'smtp.test', 'sender@example.com'
    def send_mail(*_):
        assert db.engine.pool.checkedout() == 0
    monkeypatch.setattr(email_login, 'setup', setup)
    monkeypatch.setattr(email_login, 'send_mail', send_mail)
    client = app.test_client()
    headers = {'X-DPIA-Action':'email-login'}
    assert client.post('/email/start', json={'email':'a@example.com'}, headers=headers).status_code == 200
    assert redis.hset.called
    response = client.post('/email/verify', json={'code':'123456'}, headers=headers)
    assert response.status_code == 200 and response.json['authenticated']
    assert db.engine.pool.checkedout() == 0


def test_email_db_failure_is_logged_without_leaking_details(app, monkeypatch, caplog):
    def fail():
        raise simulated_error(1040)
    monkeypatch.setattr(email_login, 'get_db_session', fail)
    response = app.test_client().post('/email/start', json={'email':'a@example.com'},
                                      headers={'X-DPIA-Action':'email-login'})
    assert response.status_code == 503
    assert 'mysql_errno=1040' in caplog.text
    assert 'private driver text' not in caplog.text + response.get_data(as_text=True)


def test_location_uses_normalized_schema_and_preserves_response(app, monkeypatch):
    def catalog(self, name, params):
        assert params == {'idioma':'es','codigo_postal_id':1}
        return {name: []}
    monkeypatch.setattr('services.dpia_client.DPIAClient.catalog', catalog)
    response = app.test_client().get('/api/catalogos/ubicacion?pais=Argentina&ciudad=cordoba&idioma=es')
    assert response.status_code == 200
    assert response.json['codigo_postal_ids'] == [1]
    assert response.json['codigos_postales'] == [{'id':1,'codigoPostal':'5000'}]
    assert db.engine.pool.checkedout() == 0


def test_location_database_failure_is_distinguishable_from_upstream(app, monkeypatch, caplog):
    def fail(*_):
        raise simulated_error(1054)
    monkeypatch.setattr('routes.catalog_routes.postal_ids_for_city', fail)
    response = app.test_client().get('/api/catalogos/ubicacion?pais=Argentina&ciudad=cordoba&idioma=es')
    assert response.status_code == 503
    assert 'mysql_errno=1054' in caplog.text
    assert 'private driver text' not in caplog.text + response.get_data(as_text=True)


def test_empty_persistent_image_queue_releases_connection(app):
    assert MySQLScrapingQuota().image_tasks() == []
    assert db.engine.pool.checkedout() == 0


def test_image_worker_releases_user_connection_before_remote_call(app, monkeypatch):
    quota = Mock()
    quota.image_task.return_value = {'lease_token':'lease','trabajo_id':'job','producto_id':'product'}
    app.extensions['scraping_quota'] = quota
    class Remote:
        def __init__(self, _): pass
        def job(self, _):
            assert db.engine.pool.checkedout() == 0
            return {'productos':[]}
    monkeypatch.setattr(base44_images, 'Base44Images', Remote)
    base44_images.process_image_task(app, {'operation_id':'op','user_id':1,'product_index':0})
    assert quota.image_task.call_args.kwargs['changes']['status'] == 'failed'
    assert db.engine.pool.checkedout() == 0
