import hashlib
import hmac
import json
import time

import pytest
from flask import Flask

from routes.office_routes import EVENTS_PATH, office_bp
from services.office import PRESETS, OfficeError, validate_layout
from utils.db import db


def persist_fixture():
    """Confirma lo escrito por el fixture a través del gestor autorizado (sin commit directo)."""
    from utils.db_session import get_db_session
    with get_db_session():
        pass

SECRET = 'office-test-key'


@pytest.fixture()
def client(tmp_path):
    app = Flask(__name__, template_folder='../templates', static_folder='../static')
    app.config.update(TESTING=True, SECRET_KEY='test-session', PWA_ACTIVATION_SECRET=SECRET,
                      SQLALCHEMY_DATABASE_URI='sqlite:///' + str(tmp_path / 'office.sqlite'))
    db.init_app(app)
    app.register_blueprint(office_bp)
    with app.app_context():
        yield app.test_client()
        db.engine.dispose()


def login(client, user_id=7):
    with client.session_transaction() as state:
        state['user_id'] = user_id


def put(client, body, action='configure-office'):
    return client.put('/api/oficina/configuracion', json=body, headers={'X-DPIA-Action': action})


def signed(client, body, secret=SECRET, stamp=None):
    raw = json.dumps(body).encode()
    stamp = str(int(time.time())) if stamp is None else stamp
    signature = hmac.new(secret.encode(), stamp.encode() + b'\n' + EVENTS_PATH.encode() + b'\n' + raw, hashlib.sha256).hexdigest()
    return client.post(EVENTS_PATH, data=raw, headers={'Content-Type': 'application/json',
                                                        'X-DPIA-Timestamp': stamp, 'X-DPIA-Signature': signature})


def layout(**changes):
    body = {'business_type': 'call_center', 'rooms': [dict(r, skills=list(r['skills'])) for r in PRESETS['call_center']]}
    body.update(changes)
    return body


def test_page_and_catalog_are_public(client):
    assert client.get('/oficina').status_code == 200
    data = client.get('/api/oficina/catalogo').get_json()
    assert set(data['presets']) == {'call_center', 'tienda', 'servicios', 'negocio'}
    assert 'link_pago' in data['skills'] and data['limits']['rooms'] == 8


def test_presets_are_valid():
    for business_type, rooms in PRESETS.items():
        assert validate_layout({'business_type': business_type, 'rooms': rooms})['rooms']


@pytest.mark.parametrize('changes', [
    {'business_type': 'casino'},
    {'rooms': []},
    {'rooms': [{'key': 'a', 'name': 'x', 'role': 'ventas', 'skills': []}]},
    {'rooms': [{'key': 'ventas', 'name': '', 'role': 'ventas', 'skills': []}]},
    {'rooms': [{'key': 'ventas', 'name': 'Ventas', 'role': 'pirata', 'skills': []}]},
    {'rooms': [{'key': 'ventas', 'name': 'Ventas', 'role': 'ventas', 'skills': ['hackear']}]},
    {'rooms': [{'key': 'ventas', 'name': 'V', 'role': 'ventas', 'skills': []}] * 2},
    {'rooms': [{'key': f'sala_{i}', 'name': 'S', 'role': 'ventas', 'skills': []} for i in range(9)]},
    {'rooms': [{'key': 'ventas', 'name': 'Ventas', 'role': 'ventas', 'skills': [], 'agent': 'x' * 25}]},
    {'rooms': [{'key': 'ventas', 'name': 'Ventas', 'role': 'ventas', 'skills': [], 'agent': 'Ana\nB'}]},
    {'rooms': [{'key': 'ventas', 'name': 'Ventas', 'role': 'ventas', 'skills': [], 'agent': 7}]},
])
def test_invalid_layouts(changes):
    with pytest.raises(OfficeError):
        validate_layout(layout(**changes))


def test_agent_name_is_optional_and_trimmed():
    rooms = validate_layout(layout(rooms=[
        {'key': 'ventas', 'name': 'Ventas', 'role': 'ventas', 'skills': [], 'agent': '  Bruno  '},
        {'key': 'cobros', 'name': 'Cobros', 'role': 'cobranzas', 'skills': [], 'agent': '   '},
        {'key': 'gerencia', 'name': 'Gerencia', 'role': 'gerencia', 'skills': []},
    ]))['rooms']
    assert rooms[0]['agent'] == 'Bruno' and 'agent' not in rooms[1] and 'agent' not in rooms[2]


def test_configuration_requires_session_and_action(client):
    assert client.get('/api/oficina/configuracion').status_code == 401
    login(client)
    office = client.get('/api/oficina/configuracion').get_json()['office']
    assert office['saved'] is False and office['revision'] == 0 and len(office['rooms']) == 5
    assert put(client, {**layout(), 'expected_revision': 0}, action='other').status_code == 403
    response = client.put('/api/oficina/configuracion', json={**layout(), 'expected_revision': 0},
                          headers={'X-DPIA-Action': 'configure-office', 'Origin': 'https://evil.example'})
    assert response.status_code == 403


def test_save_and_revision_conflict(client):
    login(client)
    rooms = layout()['rooms'][:2]
    rooms[0]['name'] = 'Mesa de entrada'
    rooms[0]['agent'] = 'Ana'
    saved = put(client, {'business_type': 'call_center', 'rooms': rooms, 'expected_revision': 0}).get_json()['office']
    assert saved['revision'] == 1 and saved['rooms'][0]['name'] == 'Mesa de entrada'
    assert client.get('/api/oficina/configuracion').get_json()['office']['rooms'][0]['agent'] == 'Ana'
    assert client.get('/api/oficina/configuracion').get_json()['office']['saved'] is True
    stale = put(client, {**layout(), 'expected_revision': 0})
    assert stale.status_code == 409
    assert put(client, {**layout(), 'expected_revision': 1}).get_json()['office']['revision'] == 2
    login(client, 8)
    assert client.get('/api/oficina/configuracion').get_json()['office']['saved'] is False


def test_signed_events_feed_only_their_owner(client):
    event = {'owner_id': 7, 'room_key': 'cobranzas', 'kind': 'cobro', 'summary': 'Se acreditó un pago', 'amount': 1500}
    assert signed(client, event, secret='wrong').status_code == 403
    assert signed(client, event, stamp=str(int(time.time()) - 900)).status_code == 400
    assert signed(client, {**event, 'kind': 'robo'}).status_code == 400
    assert signed(client, event).status_code == 201
    assert signed(client, {**event, 'owner_id': 8, 'kind': 'venta', 'summary': 'Otra cuenta'}).status_code == 201

    assert client.get('/api/oficina/actividad').status_code == 401
    login(client)
    data = client.get('/api/oficina/actividad').get_json()
    assert [e['summary'] for e in data['events']] == ['Se acreditó un pago']
    assert data['totals_24h']['cobro'] == 1 and data['totals_24h']['venta'] == 0
    last = data['events'][-1]['id']
    assert client.get(f'/api/oficina/actividad?after={last}').get_json()['events'] == []
    assert client.get('/api/oficina/actividad?after=abc').status_code == 400


def test_microsite_for_the_design_room_is_owner_scoped(client):
    from sqlalchemy import text
    from model.usuario import Usuario  # noqa: F401  (registra la tabla para la FK)
    from model.publicaciones.publicaciones import Publicacion

    Publicacion.__table__.create(db.engine, checkfirst=True)
    for pid, owner in ((1521, 7), (1600, 8)):
        db.session.execute(text(
            "INSERT INTO publicacion (id, user_id, titulo, texto, correo_electronico, descripcion, color_texto, color_titulo, estado) "
            "VALUES (:id, :owner, 'Empanadas', '-', 'a@b.c', '-', '#000', '#000', 'activo')"), {'id': pid, 'owner': owner})
    persist_fixture()
    url = '/api/oficina/micrositio?publicacion_id=1521'
    assert client.get(url).status_code == 401
    login(client)
    assert client.get('/api/oficina/micrositio?publicacion_id=abc').status_code == 400
    assert client.get('/api/oficina/micrositio?publicacion_id=1600').status_code == 404
    # Sin perfil de micrositio todavía: solo la publicación.
    data = client.get(url).get_json()
    assert data['slug'] is None and data['embed_url'] is None
    assert data['public_url'] == 'https://dpia.site/publicacion/1521'
    db.session.execute(text('CREATE TABLE micrositio_perfil (publicacion_id INTEGER PRIMARY KEY, slug VARCHAR(80))'))
    db.session.execute(text("INSERT INTO micrositio_perfil VALUES (1521, 'empanadas-del-horno')"))
    persist_fixture()
    data = client.get(url).get_json()
    assert data['embed_url'] == 'https://dpia.site/p/empanadas-del-horno?embed=1'
    assert data['editor_url'] == 'https://dpia.site/p/empanadas-del-horno/administrar'
    assert data['public_url'] == 'https://dpia.site/p/empanadas-del-horno'


def test_recent_visits_for_the_sales_room_count_only_real_recent_visitors(client):
    from datetime import datetime, timedelta

    from sqlalchemy import text

    from model.logs import Logs
    from model.publicaciones.publicaciones import Publicacion

    Publicacion.__table__.create(db.engine, checkfirst=True)
    db.session.execute(text(
        "INSERT INTO publicacion (id, user_id, titulo, texto, correo_electronico, descripcion, color_texto, color_titulo, estado) "
        "VALUES (1521, 7, 'Empanadas', '-', 'a@b.c', '-', '#000', '#000', 'activo')"))
    db.session.execute(text('CREATE TABLE micrositio_perfil (publicacion_id INTEGER PRIMARY KEY, slug VARCHAR(80))'))
    db.session.execute(text("INSERT INTO micrositio_perfil VALUES (1521, 'empanadas-del-horno')"))
    persist_fixture()
    Logs.__table__.create(db.engine, checkfirst=True)
    now = datetime.utcnow()

    def log(ip, path, minutes_ago=1, **extra):
        values = dict(user_id=None, path=path, fecha_log=now - timedelta(minutes=minutes_ago),
                      ip=ip, es_bot=False, trafico_sospechoso=False, status_code=200)
        values.update(extra)
        db.session.add(Logs(**values))

    log('10.0.0.1', '/publicacion/1521')  # visitante real, dentro de la ventana
    log('10.0.0.2', '/p/empanadas-del-horno')  # mismo micrositio, otra ruta pública
    log('10.0.0.1', '/p/empanadas-del-horno/item/9')  # misma IP otra vez: no suma de nuevo
    log('10.0.0.9', '/p/empanadas-del-horno', minutes_ago=30)  # fuera de la ventana de 5 min
    log('10.0.0.8', '/api/micrositios/mios', user_id=7)  # el dueño navegando su panel
    log('10.0.0.7', '/p/empanadas-del-horno', es_bot=True)  # bot
    log('10.0.0.6', '/p/empanadas-del-horno', trafico_sospechoso=True)  # tráfico sospechoso
    log('10.0.0.5', '/p/empanadas-del-horno', status_code=500)  # respuesta con error
    persist_fixture()

    assert client.get('/api/oficina/visitas?publicacion_id=1521').status_code == 401
    login(client)
    assert client.get('/api/oficina/visitas?publicacion_id=abc').status_code == 400
    assert client.get('/api/oficina/visitas?publicacion_id=1600').status_code == 404
    data = client.get('/api/oficina/visitas?publicacion_id=1521').get_json()
    assert data == {'success': True, 'publicacion_id': 1521, 'visitas_recientes': 2, 'ventana_minutos': 5}


def test_daily_sales_boxes_and_audit(client):
    from datetime import datetime, timedelta, timezone
    from model.office import OfficeEvent
    url = '/api/oficina/ventas'
    assert client.get(url).status_code == 401
    login(client)
    data = dict(point='Sucursal Centro', seller='Ana Pérez')
    headers = {'X-DPIA-Action': 'create-sales-box'}
    assert client.post(url, json=data).status_code == 403
    response = client.post(url, json=data, headers=headers)
    assert response.status_code == 201
    key = response.get_json()['box']['key']
    assert client.post(url, json=data, headers=headers).status_code == 409
    for target, kind, value in [(key,'venta',1200), (key,'atencion',None),
                                ('ventas','venta',None), (key,'cobro',1200)]:
        assert signed(client, dict(owner_id=7, room_key=target, kind=kind,
                                   summary='Actividad de prueba', amount=value)).status_code == 201
    db.session.add(OfficeEvent(owner_id=7, room_key=key, kind='venta', summary='Ayer',
                               amount=400, created_at=datetime.now(timezone.utc).replace(tzinfo=None)-timedelta(days=1)))
    persist_fixture()
    report = client.get(url).get_json()
    assert report['totals'] == dict(sales=2, amount=1200, priced=1, unassigned=1)
    assert report['boxes'] == [dict(**data, key=key, sales=1, amount=1200, priced=1, actions=3)]
    audit = client.get(url, query_string={'box':key}).get_json()
    assert [row['kind'] for row in audit['events']] == ['cobro','atencion','venta']
    rename = dict(key=key, seller='  Luisa   Díaz ')
    action = {'X-DPIA-Action': 'rename-sales-box'}
    assert client.patch(url, json=rename).status_code == 403
    assert client.patch(url, json=dict(key=key, seller=' '), headers=action).status_code == 400
    assert client.patch(url, json=rename, headers=action).status_code == 200
    assert client.get(url).get_json()['boxes'][0] == dict(report['boxes'][0], seller='Luisa Díaz')
    login(client, 9)
    assert client.patch(url, json=rename, headers=action).status_code == 404
    login(client)
    assert client.get(url+'?tz=bad-zone').status_code == 400
    login(client, 9)
    assert client.get(url).get_json()['boxes'] == []
    assert client.get(url+'?box='+key).status_code == 404


def test_sales_schedule(client):
    login(client)
    url = '/api/oficina/ventas'
    response = client.post(url, json=dict(point='Centro', seller='Ana'),
                           headers={'X-DPIA-Action': 'create-sales-box'})
    box = response.get_json()['box']
    headers = {'X-DPIA-Action': 'rename-sales-box'}
    schedule = dict(zone='America/Argentina/Buenos_Aires', days=[['22:00', '02:00']] + [None]*6)
    assert client.patch(url, json=dict(box, schedule=schedule), headers=headers).status_code == 200
    for invalid in [dict(schedule, zone='bad-zone'), dict(schedule, days=[]),
                    dict(schedule, days=[['09:00', '25:00']]*7)]:
        assert client.patch(url, json=dict(box, schedule=invalid), headers=headers).status_code == 400
    assert client.get(url).get_json()['boxes'][0]['schedule'] == schedule
    assert client.patch(url, json=dict(box, schedule=None), headers=headers).status_code == 200
    assert 'schedule' not in client.get(url).get_json()['boxes'][0]


def test_office_routes_use_only_the_session_manager_and_the_orm():
    """Micrositio, visitas y el resto de las rutas: sin db.session, sin SQL crudo y sin conexiones propias."""
    import ast
    from pathlib import Path

    for name in ('routes/office_routes.py', 'services/operacion_diaria.py', 'services/bot421_client.py',
                 'services/business_client.py', 'model/publicaciones/micrositio_perfil.py'):
        tree = ast.parse((Path(__file__).resolve().parents[1] / name).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'db':
                assert node.attr not in ('session', 'engine'), f'{name}:{node.lineno}'
            if isinstance(node, ast.Call):
                called = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', '')
                assert called not in ('text', 'table', 'column', 'create_engine', 'raw_connection'), f'{name}:{node.lineno}'


def test_microsite_and_visits_report_failures_and_release_connections(client, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from routes import office_routes

    login(client)

    def broken(*_args):
        raise OperationalError('SELECT', {}, Exception('conexión rota'))

    monkeypatch.setattr(office_routes, '_slug_del_negocio', broken)
    for path, error in (('micrositio', 'microsite_unavailable'), ('visitas', 'visitas_no_disponibles')):
        response = client.get(f'/api/oficina/{path}?publicacion_id=1521')
        # Una falla nunca se informa como «0 visitas».
        assert response.status_code == 503 and response.get_json() == {'success': False, 'error': error}
    assert db.engine.pool.checkedout() == 0
