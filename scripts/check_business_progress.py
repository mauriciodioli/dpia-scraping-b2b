import hashlib
import hmac
import json
from unittest.mock import patch

from flask import Flask
from routes.intent_routes import intent_bp
from services.agent_activation import PATH


def persist_fixture():
    """Confirma lo escrito por el fixture a través del gestor autorizado (sin commit directo)."""
    from utils.db_session import get_db_session
    with get_db_session():
        pass

OBJECTIVE = 'Crear un negocio de elaboración y venta de empanadas en Córdoba, Argentina.'
SECRET = 'business-integration-test-key'


def test_business_chat_never_uses_b2b_openai():
    app = Flask(__name__)
    app.register_blueprint(intent_bp)
    client = app.test_client()
    with patch('routes.intent_routes.interpret') as direct_openai:
        for confirmed in (False, True):
            result = client.post('/api/consultas/resolver-intencion', json={
                'situation': 'start', 'action': 'search', 'answers': [OBJECTIVE, 'También empanadas vegetarianas.'],
                'confirmed': confirmed, 'proposed_objective': 'Texto incompleto',
            })
            assert result.status_code == 200
            assert result.json['state'] == ('CONFIRMED' if confirmed else 'READY_TO_CONFIRM')
            assert result.json['objective'] == OBJECTIVE + '\nTambién empanadas vegetarianas.'
        direct_openai.assert_not_called()


def test_business_relay_is_owner_scoped_signed_and_recoverable():
    app = Flask(__name__)
    app.config.update(SECRET_KEY='test-session', AGENTS_INTERNAL_URL='http://agents.test',
                      PWA_ACTIVATION_SECRET=SECRET)
    app.register_blueprint(intent_bp)
    client = app.test_client()
    url = '/api/consultas/negocio/progreso'
    assert client.get(url).status_code == 401
    with client.session_transaction() as state:
        state['user_id'] = 7
    assert client.post(url, json={'objective': OBJECTIVE}).status_code == 403
    plan = {'schedule': {'id': 'fd837840-4c8c-41d0-9062-18e9f36233ac'}, 'operations': {}}

    def agents(url, *, data, headers, **options):
        assert url == 'http://agents.test' + PATH
        assert options['allow_redirects'] is False
        signed = headers['X-DPIA-Timestamp'].encode() + b'\n' + PATH.encode() + b'\n' + data
        assert headers['X-DPIA-Signature'] == hmac.new(SECRET.encode(), signed, hashlib.sha256).hexdigest()
        payload = json.loads(data)
        assert payload['owner_id'] == 7
        if payload['operation'] == 'start_business':
            assert payload == {'operation': 'start_business', 'owner_id': 7, 'objective': OBJECTIVE}
        else:
            assert payload['operation'] in ('business_progress', 'continue_business')
            assert payload['schedule_id'] == plan['schedule']['id']
        from types import SimpleNamespace
        return SimpleNamespace(status_code=200, json=lambda: {'owner_id': 7, 'business': plan})

    with patch('services.business_progress.requests.post', side_effect=agents) as transport:
        response = client.post(url, json={'objective': OBJECTIVE}, headers={'X-DPIA-Action': 'start-business'})
        assert response.status_code == 200 and response.json['business'] == plan
        response = client.get(url, query_string={'schedule_id': plan['schedule']['id']})
        assert response.status_code == 200 and response.json['business'] == plan
        assert 'no-store' in response.headers['Cache-Control']
        response = client.post(url, json={'schedule_id': plan['schedule']['id']},
                               headers={'X-DPIA-Action': 'continue-business'})
        assert response.status_code == 200 and response.json['business'] == plan
        assert transport.call_count == 3


def test_catalog_operation_11_uses_existing_continuation_and_keeps_agents_projection():
    """Operación 11: el pedido viaja por el continue-operation existente y B2B
    devuelve la proyección de Agents sin reescribirla (sin proyección local).
    La puerta de finalización (persistencia con imágenes) vive en el modal;
    aquí se verifica el contrato del relay y que nada especial bloquee la 11."""
    from types import SimpleNamespace

    app = Flask(__name__)
    app.config.update(SECRET_KEY='test-session', AGENTS_INTERNAL_URL='http://agents.test',
                      PWA_ACTIVATION_SECRET=SECRET)
    app.register_blueprint(intent_bp)
    client = app.test_client()
    with client.session_transaction() as state:
        state['user_id'] = 7
    schedule = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
    plan = {'schedule': {'id': schedule}, 'operations': {
        '10': {'state': 'COMPLETED', 'publication': {'publication_id': 123, 'microsite_id': 123,
                                                     'url': 'https://dpia.site/publicacion/123'}},
        '11': {'state': 'PENDING', 'can_continue': True, 'continuation_supported': True,
               'request_preview': 'Prepará un catálogo JSON.'},
    }}
    url = '/api/consultas/negocio/progreso'
    headers = {'X-DPIA-Action': 'continue-operation'}
    with patch('services.business_progress.requests.post', return_value=SimpleNamespace(
        status_code=200, json=lambda: {'owner_id': 7, 'business': plan}
    )) as transport:
        response = client.post(url, json={'schedule_id': schedule, 'operation_id': 11}, headers=headers)
        assert response.status_code == 200
        assert response.json['business'] == plan
        assert response.json['business']['operations']['11']['request_preview'] == 'Prepará un catálogo JSON.'
        transport.assert_called_once()
        signed = transport.call_args.kwargs
        assert json.loads(signed['data']) == {'operation': 'continue_business', 'owner_id': 7,
                                              'schedule_id': schedule, 'operation_id': 11}
        assert set(json.loads(signed['data'])) == {'operation', 'owner_id', 'schedule_id', 'operation_id'}
        assert client.post(url, json={'schedule_id': schedule, 'operation_id': 37}, headers=headers).status_code == 400
        assert client.post(url, json={'schedule_id': schedule, 'operation_id': '11'}, headers=headers).status_code == 400
        transport.assert_called_once()
        response = client.get(url, query_string={'schedule_id': schedule})
        assert response.status_code == 200
        assert response.json['business']['operations']['11'] == plan['operations']['11']


def test_continuation_relay_keeps_operation_id_and_never_uses_legacy_fallback():
    from types import SimpleNamespace

    app = Flask(__name__)
    app.config.update(SECRET_KEY='test-session', AGENTS_INTERNAL_URL='http://agents.test',
                      PWA_ACTIVATION_SECRET=SECRET)
    app.register_blueprint(intent_bp)
    client = app.test_client()
    with client.session_transaction() as state:
        state['user_id'] = 7
    payload = {'schedule_id': '57a74b01-8e37-4153-b76d-9aa6c3d42be2', 'operation_id': 34}
    headers = {'X-DPIA-Action': 'continue-operation'}
    with patch('services.business_progress.requests.post', return_value=SimpleNamespace(
        status_code=400, json=lambda: {'error': {'code': 'invalid_contract'}}
    )) as transport:
        url = '/api/consultas/negocio/progreso'
        response = client.post(url, json=payload, headers=headers)
        assert response.status_code == 409
        assert response.json['error'] == 'business_operation_continuation_unavailable'
        transport.assert_called_once()
        signed = transport.call_args.kwargs
        assert json.loads(signed['data']) == {'operation': 'continue_business', 'owner_id': 7, **payload}
        assert client.post(url, json={**payload, 'operation_id': True}, headers=headers).status_code == 400
        transport.assert_called_once()


def test_operation_13_preserves_explicit_unsupported_contract_without_fallback():
    from types import SimpleNamespace

    app = Flask(__name__)
    app.config.update(SECRET_KEY='test-session', AGENTS_INTERNAL_URL='http://agents.test',
                      PWA_ACTIVATION_SECRET=SECRET)
    app.register_blueprint(intent_bp)
    client = app.test_client()
    with client.session_transaction() as state:
        state['user_id'] = 7
    payload = {'schedule_id': '57a74b01-8e37-4153-b76d-9aa6c3d42be2', 'operation_id': 13}
    with patch('services.business_progress.requests.post', return_value=SimpleNamespace(
        status_code=409, json=lambda: {'error': 'business_operation_continuation_unavailable'}
    )) as transport:
        response = client.post('/api/consultas/negocio/progreso', json=payload,
                               headers={'X-DPIA-Action': 'continue-operation'})
        assert response.status_code == 409
        assert response.json['error'] == 'business_operation_continuation_unavailable'
        transport.assert_called_once()
        assert json.loads(transport.call_args.kwargs['data']) == {
            'operation': 'continue_business', 'owner_id': 7, **payload,
        }


def test_relationships_modal_reuses_the_existing_execution_controls():
    from pathlib import Path
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    root = Path(__file__).resolve().parents[1]
    fixture = """
    <select id="languageSelect"><option value="es">ES</option><option value="en">EN</option><option value="pl">PL</option><option value="it">IT</option></select>
    <div id="agentPage"><div class="page-head"></div></div>
    <button id="preparePrompt"></button><textarea id="promptText"></textarea>
    <div id="queryConversation"></div><div id="intentPromptSection"></div>
    <div id="intentPromptDisplay"></div><div id="intentChatMessages"></div>
    <div id="intentTaskPreview"></div><textarea id="intentChatInput"></textarea><label id="intentChatInputLabel"></label>
    """
    schedule = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
    preview = 'Proveedor sin comercio_id confirmado: Molino Sur. Verificá la publicación 9 y el producto 101.'
    operation = {'state': 'PENDING', 'continuation_supported': True,
                 'can_continue': True, 'request_preview': preview}
    plan = {'schedule': {'id': schedule}, 'job': {'state': 'DELIVERED'}, 'operations': {
        '7': {'state': 'COMPLETED', 'text': 'Proveedores de la empresa existente'},
        '10': {'state': 'COMPLETED', 'publication': {'publication_id': 9}},
        '13': operation,
    }, 'tasks': [{'id': 'inventory', 'operation_id': 13, 'state': 'COMPLETED',
                  'tool': 'business_list_resources', 'attempts': [{'worker_id': 'mcp-worker'}]}]}

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page()
        page.clock.install()
        page.route('http://b2b.test/**', lambda route: route.fulfill(content_type='text/html', body=fixture))
        page.goto('http://b2b.test/?business_schedule=' + schedule)
        page.evaluate("""() => {
          window.queryJourney='start';
          window.queryMode='buscar';
          window.currentEmail='owner@example.test';
          window.calls=[];
          window.fetch=(url,options)=>new Promise(resolve=>calls.push({url,options,resolve}));
          window.reply=(index,body)=>calls[index].resolve({ok:true,json:async()=>({business:body})});
        }""")
        page.add_script_tag(path=root / 'src/static/i18n.js')
        page.add_script_tag(path=root / 'src/static/intent-chat-gate.js')
        open_modal = page.get_by_role('button', name='Preparando tu negocio')
        modal = page.locator('#businessPrototype')
        row = modal.locator('[data-business-operation="13"]')
        open_modal.click()
        page.evaluate('(plan) => reply(0,plan)', plan)
        row.get_by_text('Ver solicitud a Agents', exact=True).click()
        expect(row.locator('pre')).to_have_text(preview)
        expect(row.locator('[data-state=pending]')).to_be_visible()
        row.get_by_role('button', name='Continuar', exact=True).click()
        expect(row.locator('.business-operation-spinner')).to_have_count(1)
        expect(row.get_by_role('button', name='Continuar', exact=True)).to_have_count(0)
        assert page.evaluate('JSON.parse(calls[1].options.body)') == {'schedule_id': schedule, 'operation_id': 13}
        modal.get_by_role('button', name='Cerrar', exact=True).click()
        open_modal.click()
        assert page.evaluate('calls[2].url').endswith('?schedule_id=' + schedule)
        operation.update(state='RUNNING', can_continue=False)
        page.evaluate('(plan) => reply(2,plan)', plan)
        expect(row.locator('[data-state=running]')).to_be_visible()
        expect(row.locator('.business-operation-spinner')).to_have_count(1)

        operation.pop('state')
        operation.update(text='{"pendientes":["Proveedor sin comercio_id confirmado: Molino Sur"]}',
                         assessment={'manager_decision': 'ACCEPT'})
        page.clock.run_for(6500)
        page.evaluate('(plan) => reply(3,plan)', plan)
        expect(row.locator('[data-state=unconfirmed]')).to_be_visible()
        expect(row.locator('[data-state=done]')).to_have_count(0)
        row.get_by_text('Ver resultado', exact=True).click()
        expect(row.get_by_text('Proveedor sin comercio_id confirmado: Molino Sur', exact=True)).to_be_visible()
        row.get_by_text('Evaluación del resultado', exact=True).click()
        expect(row.get_by_text('Manager · ACCEPT')).to_be_visible()
        row.get_by_text('Tareas e intentos', exact=True).click()
        expect(row.get_by_text('Worker mcp-worker')).to_be_visible()

        operation.update(state='FAILED', can_continue=True, error='business_relationships_pending')
        page.clock.run_for(6500)
        page.evaluate('(plan) => reply(4,plan)', plan)
        row.get_by_role('button', name='Reintentar').click()
        assert page.evaluate('JSON.parse(calls[5].options.body)') == {'schedule_id': schedule, 'operation_id': 13}
        operation.update(state='COMPLETED', can_continue=False,
                         relationships_persisted={'publication_id': 9, 'product_ids': [101]},
                         text='{"publication_id":9,"product_ids":[101]}')
        operation.pop('error')
        page.evaluate('(plan) => reply(5,plan)', plan)
        page.clock.run_for(100)
        page.evaluate('(plan) => reply(6,plan)', plan)
        expect(row.locator('[data-state=done]')).to_be_visible()
        expect(row.get_by_role('button', name='Reintentar')).to_have_count(0)
        assert page.evaluate("calls.filter(call=>call.options.method==='POST').length") == 2
        for lang, label in [('en','View request to Agents'), ('pl','Wyświetl żądanie wysłane do Agents'),
                            ('it','Visualizza la richiesta ad Agents'), ('es','Ver solicitud a Agents')]:
            page.locator('#languageSelect').evaluate(
                "(select, lang) => { select.value=lang; select.dispatchEvent(new Event('change')); }", lang)
            expect(row.get_by_text(label, exact=True)).to_have_count(1)
            expect(row.locator('pre')).to_have_text(preview)
        browser.close()


def test_business_modal_tracks_parallel_operations_and_preserves_existing_results():
    from pathlib import Path
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    root = Path(__file__).resolve().parents[1]
    fixture = '''
    <div id="agentPage"><div class="page-head"></div></div>
    <button id="preparePrompt"></button><textarea id="promptText"></textarea>
    <div id="queryConversation"></div><div id="intentPromptSection"></div>
    <div id="intentPromptDisplay"></div><div id="intentChatMessages"></div>
    <div id="intentTaskPreview"></div><textarea id="intentChatInput"></textarea><label id="intentChatInputLabel"></label>
    '''
    schedule = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
    plan = {'schedule': {'id': schedule}, 'job': {'state': 'RUNNING'}, 'operations': {
        '7': {'text': 'Resultado conservado de proveedores de empanadas en Guadalajara.'},
        '34': {'state': 'PENDING', 'can_continue': True},
        '23': {'state': 'PENDING', 'can_continue': True},
        '35': {'state': 'WAITING_DEPENDENCY', 'can_continue': False},
    }}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page(viewport={'width': 390, 'height': 720})
        page.clock.install()
        page.route('http://b2b.test/**', lambda route: route.fulfill(content_type='text/html', body=fixture))
        page.goto('http://b2b.test/?business_schedule=' + schedule)
        page.evaluate('''() => {
          window.queryJourney='start';
          window.queryMode='buscar';
          window.currentEmail='owner@example.test';
          window.calls=[];
          window.fetch=(url,options)=>new Promise(resolve=>calls.push({url,options,resolve}));
          window.reply=(index,body)=>calls[index].resolve({ok:true,json:async()=>({business:body})});
        }''')
        page.add_style_tag(path=root / 'src/static/intent-chat.css')
        page.add_script_tag(path=root / 'src/static/intent-chat-gate.js')
        page.get_by_role('button', name='Preparando tu negocio').click()
        assert page.evaluate('calls[0].url') == '/api/consultas/negocio/progreso?schedule_id=' + schedule
        page.evaluate('(plan) => reply(0,plan)', plan)
        modal = page.locator('#businessPrototype')
        def row(operation):
            return modal.locator(f'[data-business-operation="{operation}"]')

        row(7).locator('summary').click()
        expect(row(7).locator('details')).to_have_attribute('open', '')
        expect(row(8).locator('.business-operation-spinner')).to_have_count(0)
        expect(row(35).locator('[data-state=waiting]')).to_be_visible()
        expect(row(35).get_by_role('button',name='Continuar')).to_have_count(0)
        expect(modal.get_by_role('button',name='Continuar tareas pendientes')).to_have_count(0)
        row(34).get_by_role('button',name='Continuar').click()
        row(23).get_by_role('button',name='Continuar').click()
        expect(modal.locator('.business-operation-spinner')).to_have_count(2)
        assert page.evaluate('calls.slice(1).map(call => JSON.parse(call.options.body).operation_id)') == [34, 23]
        assert page.evaluate("calls.slice(1).every(call => call.options.headers['X-DPIA-Action']==='continue-operation')")
        assert row(23).locator('.business-step-controls').evaluate(
            '(node) => node.getBoundingClientRect().right <= node.closest("dialog").getBoundingClientRect().right')
        scroll = modal.evaluate('(node) => {node.scrollTop=450; return node.scrollTop;}')
        page.evaluate('(plan) => {reply(1,plan); reply(2,plan);}', plan)
        page.clock.run_for(100)
        assert page.evaluate('calls.length') == 4
        plan['operations']['34'] = {'state': 'RUNNING'}
        plan['operations']['23'] = {'state': 'FAILED', 'can_continue': True, 'error': 'Proveedor no disponible'}
        plan['operations']['35'] = {'state': 'QUEUED'}
        page.evaluate('(plan) => reply(3,plan)', plan)
        expect(row(34).locator('[data-state=running]')).to_have_text('En ejecución')
        expect(row(35).locator('[data-state=queued]')).to_have_text('En cola')
        expect(row(23)).to_contain_text('Proveedor no disponible')
        expect(row(23).get_by_role('button',name='Reintentar')).to_be_enabled()
        expect(row(7).locator('details')).to_have_attribute('open', '')
        expect(row(7)).to_contain_text('Resultado conservado de proveedores de empanadas en Guadalajara.')
        assert modal.evaluate('(node) => node.scrollTop') == scroll
        page.clock.run_for(6500)
        assert page.evaluate('calls.length') == 5
        page.clock.run_for(6500)
        assert page.evaluate('calls.length') == 5
        modal.get_by_role('button',name='Cerrar').click()
        assert page.evaluate('calls[4].options.signal.aborted')
        page.clock.run_for(7000)
        assert page.evaluate('calls.length') == 5
        page.get_by_role('button', name='Preparando tu negocio').click()
        assert page.evaluate('calls[5].url') == '/api/consultas/negocio/progreso?schedule_id=' + schedule
        plan['operations'].pop('34')
        plan['content'] = {'available': True, 'state': 'SCHEDULED'}
        page.evaluate('(plan) => reply(5,plan)', plan)
        expect(row(34).locator('[data-state=scheduled]')).to_have_text('Programada')
        expect(row(34).locator('.business-operation-spinner')).to_have_count(1)
        expect(row(7)).to_contain_text('Resultado conservado de proveedores de empanadas en Guadalajara.')
        page.clock.run_for(6500)
        plan['operations']['34'] = {'state': 'REVIEWING', 'text': 'Preparación comercial existente',
            'assessment': {'manager_decision': 'ACCEPT', 'result_classification': 'INSUFFICIENT_EVIDENCE',
                           'review_status': 'PENDING_REVIEW'}}
        page.evaluate('(plan) => reply(6,plan)', plan)
        expect(row(34).locator('[data-state=review]')).to_have_text('En revisión')
        expect(row(34)).to_contain_text('Pendiente de revisión humana')
        expect(row(34).get_by_role('button', name='Continuar')).to_have_count(0)
        browser.close()


def test_microsite_confirmation_reuses_bot_locations_and_validates_catalog_ids():
    from types import SimpleNamespace
    from model.codigoPostal import CodigoPostal, GeoPais, GeoCiudad, GeoCiudadCodigoPostal
    from model.usuario import Usuario
    from services.business_publication import confirm_publication
    from utils.db import db
    from utils.db_session import get_db_session

    app = Flask(__name__)
    app.config.update(SECRET_KEY='test-session', SQLALCHEMY_DATABASE_URI='sqlite:///:memory:')
    db.init_app(app)
    app.register_blueprint(intent_bp)
    client = app.test_client()
    path = '/api/consultas/negocio/ubicaciones'
    assert client.get(path).status_code == 401
    with client.session_transaction() as state:
        state['user_id'] = 7
    cities = [{'id': 42, 'pais': 'México', 'ciudad': 'Guadalajara', 'codigoPostal': '44100', 'idioma': 'es'},
              {'id': 43, 'pais': 'México', 'ciudad': 'Guadalajara', 'codigoPostal': '44200', 'idioma': 'es'}]
    countries = [{'pais': 'México', 'code': 'MX', 'idiomas': ['es']}]
    with patch('services.business_publication.requests.post') as bot:
        def reply(url, **options):
            data = cities if options['json'] else countries
            assert options['allow_redirects'] is False
            return SimpleNamespace(status_code=200, raise_for_status=lambda: None,
                                   json=lambda: {'ok': True, 'data': data})
        bot.side_effect = reply
        assert client.get(path).json['locations'] == countries
        assert client.get(path, query_string={'country': 'México'}).json['locations'] == cities
        assert bot.call_count == 2

    def bot_catalog(url, **options):
        request = options['json']
        assert options['headers']['Cache-Control'] == 'no-cache'
        assert (request['codigo_postal'], request['idioma']) == ('52-200', 'pl')
        if url.endswith('/social-media-publicaciones-obtener-ambitos-disponibles/'):
            rows = [{'id': 82, 'nombre': '🏥 Zdrowie', 'valor': 'Health'},
                    {'id': 150, 'nombre': '🏪 Lokalne firmy', 'valor': 'negocios-locales'},
                    {'id': 17, 'nombre': 'Wiadomości', 'valor': 'noticias'}]
        else:
            assert url.endswith('/dpiaAmbitosPrioridad/categorias/por-ambito')
            assert request['ambito_id'] == 150
            rows = {'success': True, 'categorias': [{'id': 11, 'nombre': 'Gastronomia'}]}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: rows)

    payload = {'codigo_postal_id': 42, 'ambito_id': 150, 'categoria_id': 11,
               'language': 'pl', 'title': 'Empanadas GDL', 'description': 'Recién horneadas.'}
    schedule = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
    url = '/api/consultas/negocio/progreso'
    body = {'schedule_id': schedule, 'operation_id': 10, 'publication_context': payload}
    headers = {'X-DPIA-Action': 'continue-operation'}
    with app.app_context(), patch('services.business_publication.requests.post', side_effect=bot_catalog):
        db.create_all()
        db.session.execute(Usuario.__table__.insert().values(id=7, correo_electronico='fixture@example.test', activo=True))
        db.session.add_all([GeoPais(id=1, nombre='Polonia', iso2='PL'),
                            GeoCiudad(id=1, nombre='Wrocław', pais_id=1),
                            CodigoPostal(id=42, codigoPostal='52-200', pais_id=1),
                            GeoCiudadCodigoPostal(ciudad_id=1, codigo_postal_id=42, pais_id=1)])
        persist_fixture()
        verified = confirm_publication(payload, 7)
        assert verified['country'] == 'Polonia' and verified['postal_code'] == '52-200'
        path = '/api/consultas/negocio/catalogo-micrositio'
        params = {'codigo_postal_id': 42, 'idioma': 'pl'}
        response = client.get(path, query_string=params)
        assert response.json['items'] == [{'id': 82, 'nombre': '🏥 Zdrowie'},
            {'id': 150, 'nombre': '🏪 Lokalne firmy'}, {'id': 17, 'nombre': 'Wiadomości'}]
        assert 'no-store' in response.headers['Cache-Control']
        response = client.get(path, query_string={**params, 'ambito_id': 150})
        assert response.json['items'] == [{'id': 11, 'nombre': 'Gastronomia'}]
        with patch('services.business_progress.relay_business') as relay:
            relay.return_value = None
            assert client.post(url, json=body, headers=headers).status_code == 404
            relay.assert_called_once_with(7, schedule_id=schedule)
            relay.reset_mock()
            relay.return_value = {'operations': {'10': {'can_continue': True}}}
            bad = {**payload, 'categoria_id': 999}
            assert client.post(url, json={**body, 'publication_context': bad}, headers=headers).status_code == 400
            relay.assert_called_once_with(7, schedule_id=schedule)
            relay.reset_mock()
            assert client.post(url, json=body, headers=headers).status_code == 200
            assert relay.call_args.kwargs['publication_context'] == verified


def test_microsite_modal_cancels_then_confirms_the_selected_guadalajara_postal_code():
    from pathlib import Path
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    root = Path(__file__).resolve().parents[1]
    fixture = '''
    <div id="agentPage"><div class="page-head"></div></div>
    <button id="preparePrompt"></button><textarea id="promptText"></textarea>
    <div id="queryConversation"></div><div id="intentPromptSection"></div>
    <div id="intentPromptDisplay"></div><div id="intentChatMessages"></div>
    <div id="intentTaskPreview"></div><textarea id="intentChatInput"></textarea><label id="intentChatInputLabel"></label>
    '''
    schedule = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
    plan = {'schedule': {'id': schedule, 'configuration': {'request': {
        'objective': 'Crear un negocio de empanadas en Guadalajara, México.'}}}, 'operations': {
        '10': {'state': 'PENDING', 'can_continue': True, 'needs_confirmation': True},
        '34': {'text': 'Contenido preparado', 'content': {'title': 'Empanadas GDL',
                'description': 'Recién horneadas.', 'category': 'Empanadas horneadas (preliminar)'}},
        '35': {'text': 'Galería existente', 'images': [
            {'url': f'https://storage.googleapis.com/bucket_202404/business/7/{schedule}-{char*64}.png'}
            for char in 'abc']}}}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page(viewport={'width': 390, 'height': 720})
        submissions = []

        def routes(route):
            from urllib.parse import parse_qs, urlsplit
            parsed = urlsplit(route.request.url)
            path, args = parsed.path, parse_qs(parsed.query)
            if path == '/api/consultas/negocio/progreso':
                if route.request.method == 'POST':
                    submissions.append(route.request.post_data_json)
                    plan['operations']['10'] = {'state': 'SCHEDULED', 'can_continue': False}
                route.fulfill(json={'business': plan})
            elif path == '/api/consultas/negocio/ubicaciones':
                data = [{'pais': 'México', 'code': 'MX', 'idiomas': ['es']},
                        {'pais': 'Polonia', 'code': 'PL', 'idiomas': ['pl']}]
                if args.get('country') == ['México']:
                    data = [{'id': number, 'pais': 'México', 'ciudad': 'Guadalajara', 'codigoPostal': code}
                            for number, code in ((42, '44100'), (43, '44200'))]
                elif args.get('country') == ['Polonia']:
                    data = [{'id': 52, 'pais': 'Polonia', 'ciudad': 'Wrocław', 'codigoPostal': '52-200'}]
                route.fulfill(json={'locations': data})
            elif path == '/api/consultas/negocio/catalogo-micrositio':
                if args['codigo_postal_id'] == ['52']:
                    assert args['idioma'] == ['pl']
                    items = ([{'id': 200, 'nombre': 'Gastronomia'}] if args.get('ambito_id') == ['150']
                             else [{'id': 82, 'nombre': '🏥 Zdrowie'}, {'id': 150, 'nombre': '🏪 Lokalne firmy'}])
                else:
                    items = ([{'id': 11, 'nombre': 'Empanadas'}] if 'ambito_id' in args
                             else [{'id': 10, 'nombre': 'Gastronomía'}])
                route.fulfill(json={'items': items})
            else:
                route.fulfill(content_type='text/html', body=fixture)

        page.route('https://storage.googleapis.com/**', lambda route: route.abort())
        page.route('http://b2b.test/**', routes)
        page.goto('http://b2b.test/?business_schedule=' + schedule)
        page.evaluate("window.currentEmail='owner@example.test';window.queryJourney='start';window.queryMode='buscar'")
        page.add_style_tag(path=root / 'src/static/intent-chat.css')
        page.add_script_tag(path=root / 'src/static/intent-chat-gate.js')
        page.get_by_role('button', name='Preparando tu negocio').click()
        row = page.locator('[data-business-operation="10"]')
        editor = page.get_by_role('dialog', name='Confirmá los datos del micrositio')
        row.get_by_role('button', name='Continuar').click()
        expect(editor.get_by_label('País')).to_have_value('México')
        expect(editor.get_by_role('combobox', name='Ciudad', exact=True)).to_have_value('guadalajara')
        expect(editor.get_by_role('combobox', name='Ciudad', exact=True)).to_contain_text('44100, 44200')
        expect(editor.get_by_label('Código postal')).to_have_value('')
        expect(editor.get_by_label('Idioma')).to_have_value('es')
        expect(editor.get_by_role('img')).to_have_count(3)
        editor.get_by_label('País').select_option('Polonia')
        editor.get_by_role('combobox', name='Ciudad', exact=True).select_option('wrocław')
        expect(editor.get_by_label('Código postal')).to_have_value('52')
        expect(editor.get_by_label('Idioma')).to_have_value('pl')
        scope = editor.get_by_role('combobox', name='Ámbito', exact=True)
        expect(scope.locator('option[value="82"]')).to_have_text('🏥 Zdrowie')
        expect(scope.locator('option[value="150"]')).to_have_text('🏪 Lokalne firmy')
        expect(scope.locator('option')).to_have_count(3)
        scope.select_option('150')
        expect(editor.get_by_role('combobox', name='Categoría', exact=True)
               .locator('option[value="200"]')).to_have_text('Gastronomia')
        editor.get_by_role('button', name='Cancelar').click()
        expect(editor).to_have_count(0)
        assert not submissions
        row.get_by_role('button', name='Continuar').click()
        editor.get_by_label('Código postal').select_option('43')
        expect(editor.get_by_role('combobox', name='Ámbito', exact=True)).to_have_value('10')
        expect(editor.get_by_role('combobox', name='Categoría', exact=True)).to_have_value('11')
        editor.get_by_role('button', name='Confirmar y crear micrositio').click()
        expect(row.locator('.business-operation-spinner')).to_be_visible()
        expect(editor).to_have_count(0)
        assert submissions == [{'schedule_id': schedule, 'operation_id': 10, 'publication_context': {
            'codigo_postal_id': 43, 'ambito_id': 10, 'categoria_id': 11, 'language': 'es',
            'title': 'Empanadas GDL', 'description': 'Recién horneadas.'}}]
        browser.close()


def test_microsite_worker_persistence_reuses_publication_and_gallery_on_replay():
    from model.codigoPostal import CodigoPostal, GeoPais, GeoCiudad, GeoCiudadCodigoPostal
    from model.publicaciones.ambitoCategoria import AmbitoCategoria
    from model.publicaciones.ambitos import Ambitos
    from model.publicaciones.publicacion_imagen_video import Public_imagen_video
    from model.publicaciones.publicaciones import Publicacion
    from model.usuario import Usuario
    from services.business_publication import publish
    from utils.db import db
    from utils.db_session import get_db_session

    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
    db.init_app(app)
    context = {'country': 'México', 'city': 'Guadalajara', 'postal_code': '44100', 'language': 'es',
               'scope': 'Gastronomía', 'category': 'Empanadas', 'title': 'Empanadas GDL',
               'description': 'Recién horneadas.', 'codigo_postal_id': 1, 'ambito_id': 10, 'categoria_id': 11}
    schedule = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
    photos = [f'https://storage.googleapis.com/bucket_202404/business/7/{schedule}-{char*64}.png'
              for char in 'abc']
    body = {'owner_id': 7, 'business_id': schedule, 'content': context, 'photos': photos}
    with app.app_context(), patch('services.business_publication.confirm_publication', return_value=context), \
            patch('services.business_publication.verify_site') as verify:
        db.create_all()
        with get_db_session() as session:
            user = Usuario('fixture@example.test')
            user.id = 7
            scope = Ambitos('Gastronomía', '', idioma='es', valor='gastronomía')
            scope.id = 10
            category = AmbitoCategoria('Empanadas', '', 'blue', idioma='es', valor='empanadas')
            category.id = 11
            from model.idioma import Idioma
            from model.publicaciones.ambitoCategoriaRelation import AmbitoCategoriaRelation
            category.categoria_general_id = scope.ambito_general_id = 1
            session.add_all((user, scope, category, AmbitoCategoriaRelation(10, 11, 'ACTIVO'),
                             Idioma(id=1, codigo='es', nombre='Español'),
                             GeoPais(id=1, nombre='México', iso2='MX'),
                             GeoCiudad(id=1, nombre='Guadalajara', pais_id=1),
                             CodigoPostal(id=1, codigoPostal='44100', pais_id=1),
                             GeoCiudadCodigoPostal(ciudad_id=1, codigo_postal_id=1, pais_id=1)))
        first = publish(json.dumps(body)).json
        second = publish(json.dumps(body)).json
        assert first == second
        assert first['url'] == f"https://dpia.site/publicacion/{first['publication_id']}"
        assert Publicacion.query.count() == 1
        assert Public_imagen_video.query.count() == 3
        assert publish(json.dumps({**body, 'owner_id': 8}))[1] == 400
        assert verify.call_count == 2



def test_cart_operation_12_points_to_microsite_payments_and_never_collects_keys():
    from pathlib import Path
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    root = Path(__file__).resolve().parents[1]
    fixture = """
    <select id="languageSelect"><option value="es">ES</option></select>
    <div id="agentPage"><div class="page-head"></div></div>
    <button id="preparePrompt"></button><textarea id="promptText"></textarea>
    <div id="queryConversation"></div><div id="intentPromptSection"></div>
    <div id="intentPromptDisplay"></div><div id="intentChatMessages"></div>
    <div id="intentTaskPreview"></div><textarea id="intentChatInput"></textarea><label id="intentChatInputLabel"></label>
    """
    schedule = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
    url = 'https://dpia.site/p/empanadas-del-horno-gdl/administrar#micro-payment-editor'
    cart = {'state': 'PENDING', 'needs_payment_setup': True, 'error': 'business_cart_payments_missing',
            'can_continue': False, 'continuation_supported': False, 'waiting_for': [], 'configure_url': url,
            'payments': {'payments_authorized': False, 'checkout_enabled': False, 'cart_enabled': False,
                         'providers': [{'provider': 'mercado_pago', 'environment': 'production',
                                        'enabled': True, 'verified': True}]}}
    plan = {'schedule': {'id': schedule}, 'job': {'state': 'DELIVERED'}, 'operations': {
        '10': {'state': 'COMPLETED', 'publication': {'publication_id': 1521}},
        '11': {'state': 'COMPLETED', 'catalog_persisted': {'elementos': []}},
        '12': cart}, 'tasks': []}

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page()
        page.clock.install()
        page.route('http://b2b.test/**', lambda route: route.fulfill(content_type='text/html', body=fixture))
        page.goto('http://b2b.test/?business_schedule=' + schedule)
        page.evaluate("""() => {
          window.queryJourney='start';
          window.queryMode='buscar';
          window.currentEmail='owner@example.test';
          window.calls=[];
          window.fetch=(url,options)=>new Promise(resolve=>calls.push({url,options,resolve}));
          window.reply=(index,body)=>calls[index].resolve({ok:true,json:async()=>({business:body})});
        }""")
        page.add_script_tag(path=root / 'src/static/i18n.js')
        page.add_script_tag(path=root / 'src/static/intent-chat-gate.js')
        modal = page.locator('#businessPrototype')
        row = modal.locator('[data-business-operation="12"]')
        page.get_by_role('button', name='Preparando tu negocio').click()
        page.evaluate('(plan) => reply(0,plan)', plan)
        expect(row.locator('[data-state=pending]')).to_be_visible()
        expect(row.get_by_text('El micrositio todavía no tiene un medio de pago activo en Bot421.')).to_be_visible()
        expect(row.get_by_role('button', name='Continuar', exact=True)).to_have_count(0)

        notice = page.locator('.business-payments-dialog')
        expect(notice).to_be_visible()  # opens by itself once
        expect(notice.get_by_role('heading', name='Configurá el tipo de pago')).to_be_visible()
        link = notice.get_by_role('link', name='Abrir medios de pago del micrositio')
        assert link.get_attribute('href') == url
        assert link.get_attribute('target') == '_blank'
        assert 'noopener' in link.get_attribute('rel')
        assert notice.locator('input').count() == 0  # no keys in B2B
        notice.get_by_role('button', name='Cerrar').click()
        expect(notice).to_have_count(0)
        expect(row.get_by_text('Configurá el tipo de pago desde tu micrositio.', exact=False)).to_be_visible()
        assert row.get_by_role('link', name='Abrir medios de pago del micrositio').get_attribute('href') == url
        page.clock.run_for(6500)
        page.evaluate('(plan) => reply(1,plan)', plan)
        expect(page.locator('.business-payments-dialog')).to_have_count(0)  # not reopened on every poll

        # Agents re-checks Bot421 on the regular progress poll; no POST is ever sent.
        cart.clear()
        cart.update(state='COMPLETED', completion_basis='BOT421_CHECKOUT_READBACK', waiting_for=[],
                    text='Carrito y checkout habilitados en Bot421 para la publicación 1521.')
        page.clock.run_for(6500)
        page.evaluate('(plan) => reply(2,plan)', plan)
        expect(row.locator('[data-state=done]')).to_be_visible()
        expect(row.get_by_role('link', name='Abrir medios de pago del micrositio')).to_have_count(0)
        assert page.evaluate("calls.filter(call=>call.options?.method==='POST').length") == 0

        # A link outside the microsite admin is never offered.
        cart.clear()
        cart.update(state='PENDING', needs_payment_setup=True, configure_url='https://evil.example/pagos',
                    error='business_cart_payments_missing')
        page.clock.run_for(6500)
        page.evaluate('(plan) => reply(3,plan)', plan)
        expect(row.get_by_text('Configurá el tipo de pago desde tu micrositio.', exact=False)).to_be_visible()
        expect(row.locator('a')).to_have_count(0)
        expect(page.locator('.business-payments-dialog')).to_have_count(0)
        browser.close()


def test_budget_operation_18_uses_the_same_continue_retry_and_spinner_controls():
    from pathlib import Path
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    root = Path(__file__).resolve().parents[1]
    fixture = """
    <select id="languageSelect"><option value="es">ES</option></select>
    <div id="agentPage"><div class="page-head"></div></div>
    <button id="preparePrompt"></button><textarea id="promptText"></textarea>
    <div id="queryConversation"></div><div id="intentPromptSection"></div>
    <div id="intentPromptDisplay"></div><div id="intentChatMessages"></div>
    <div id="intentTaskPreview"></div><textarea id="intentChatInput"></textarea><label id="intentChatInputLabel"></label>
    """
    schedule = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
    preview = 'Prepará la estimación de ventas mensuales para el presupuesto comercial.\npublicacion_id: 1521'
    budget = {'state': 'PENDING', 'continuation_supported': True, 'can_continue': True,
              'waiting_for': [], 'request_preview': preview}
    plan = {'schedule': {'id': schedule}, 'job': {'state': 'DELIVERED'}, 'operations': {
        '13': {'state': 'COMPLETED', 'relationships_persisted': {'publication_id': 1521}, 'text': '{"publication_id":1521}'},
        '18': budget}, 'tasks': []}

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page()
        page.clock.install()
        page.route('http://b2b.test/**', lambda route: route.fulfill(content_type='text/html', body=fixture))
        page.goto('http://b2b.test/?business_schedule=' + schedule)
        page.evaluate("""() => {
          window.queryJourney='start';
          window.queryMode='buscar';
          window.currentEmail='owner@example.test';
          window.calls=[];
          window.fetch=(url,options)=>new Promise(resolve=>calls.push({url,options,resolve}));
          window.reply=(index,body)=>calls[index].resolve({ok:true,json:async()=>({business:body})});
        }""")
        page.add_script_tag(path=root / 'src/static/i18n.js')
        page.add_script_tag(path=root / 'src/static/intent-chat-gate.js')
        open_modal = page.get_by_role('button', name='Preparando tu negocio')
        modal = page.locator('#businessPrototype')
        row = modal.locator('[data-business-operation="18"]')
        open_modal.click()
        page.evaluate('(plan) => reply(0,plan)', plan)
        expect(row.locator('[data-state=pending]')).to_be_visible()
        expect(row.get_by_text('Falta un proceso de cotización operativa', exact=False)).to_have_count(0)
        row.get_by_text('Ver solicitud a Agents', exact=True).click()
        expect(row.locator('pre')).to_have_text(preview)

        row.get_by_role('button', name='Continuar', exact=True).click()
        expect(row.locator('.business-operation-spinner')).to_have_count(1)
        assert page.evaluate('JSON.parse(calls[1].options.body)') == {'schedule_id': schedule, 'operation_id': 18}
        modal.get_by_role('button', name='Cerrar', exact=True).click()
        open_modal.click()
        budget.update(state='RUNNING', can_continue=False)
        page.evaluate('(plan) => reply(2,plan)', plan)
        expect(row.locator('[data-state=running]')).to_be_visible()
        expect(row.locator('.business-operation-spinner')).to_have_count(1)

        budget.update(state='FAILED', can_continue=True, error='business_budget_unverified')
        page.clock.run_for(6500)
        page.evaluate('(plan) => reply(3,plan)', plan)
        expect(row.locator('[data-state=error]')).to_be_visible()
        row.get_by_role('button', name='Reintentar').click()
        assert page.evaluate('JSON.parse(calls[4].options.body)') == {'schedule_id': schedule, 'operation_id': 18}

        budget.clear()
        budget.update(state='COMPLETED', can_continue=False, continuation_supported=True, waiting_for=[],
                      budget_persisted={'publication_id': 1521},
                      text=json.dumps({'publication_id': 1521, 'productos': 2, 'moneda': 'MXN',
                                       'ganancia_mensual_medio': '6750.00', 'idempotency_key': 'agents-op18-x',
                                       'escenarios': [{'nombre': 'medio', 'ganancia_mensual': '6750.00'}]}))
        page.evaluate('(plan) => reply(4,plan)', plan)
        page.clock.run_for(100)
        page.evaluate('(plan) => reply(5,plan)', plan)
        expect(row.locator('[data-state=done]')).to_be_visible()
        expect(row.get_by_role('button', name='Reintentar')).to_have_count(0)
        expect(row.get_by_role('button', name='Continuar', exact=True)).to_have_count(0)
        row.get_by_text('Ver resultado', exact=True).click()
        expect(row.get_by_text('Ganancia mensual (escenario medio)')).to_be_visible()
        expect(row.get_by_text('6750.00').first).to_be_visible()
        browser.close()


def test_completed_budget_can_be_generated_again():
    from pathlib import Path
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    root = Path(__file__).resolve().parents[1]
    fixture = """
    <select id="languageSelect"><option value="es">ES</option></select>
    <div id="agentPage"><div class="page-head"></div></div>
    <button id="preparePrompt"></button><textarea id="promptText"></textarea>
    <div id="queryConversation"></div><div id="intentPromptSection"></div>
    <div id="intentPromptDisplay"></div><div id="intentChatMessages"></div>
    <div id="intentTaskPreview"></div><textarea id="intentChatInput"></textarea><label id="intentChatInputLabel"></label>
    """
    schedule = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'
    plan = {'schedule': {'id': schedule}, 'job': {'state': 'DELIVERED'}, 'operations': {
        '18': {'state': 'COMPLETED', 'continuation_supported': True, 'can_continue': True, 'can_regenerate': True,
               'budget_persisted': {'publication_id': 1521}, 'waiting_for': [],
               'text': json.dumps({'publication_id': 1521, 'productos': 4})}}, 'tasks': []}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page()
        page.route('http://b2b.test/**', lambda route: route.fulfill(content_type='text/html', body=fixture))
        page.goto('http://b2b.test/?business_schedule=' + schedule)
        page.evaluate("""() => {
          window.queryJourney='start'; window.queryMode='buscar'; window.currentEmail='owner@example.test';
          window.calls=[]; window.fetch=(url,options)=>new Promise(resolve=>calls.push({url,options,resolve}));
          window.reply=(index,body)=>calls[index].resolve({ok:true,json:async()=>({business:body})});
        }""")
        page.add_script_tag(path=root / 'src/static/i18n.js')
        page.add_script_tag(path=root / 'src/static/intent-chat-gate.js')
        page.get_by_role('button', name='Preparando tu negocio').click()
        page.evaluate('(plan) => reply(0,plan)', plan)
        row = page.locator('#businessPrototype [data-business-operation="18"]')
        expect(row.locator('[data-state=done]')).to_be_visible()
        row.get_by_role('button', name='Generar de nuevo').click()
        assert page.evaluate('JSON.parse(calls[1].options.body)') == {'schedule_id': schedule, 'operation_id': 18}
        browser.close()
