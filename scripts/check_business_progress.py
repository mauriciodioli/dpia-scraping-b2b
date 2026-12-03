import hashlib
import hmac
import json
from unittest.mock import patch

from flask import Flask
from routes.intent_routes import intent_bp
from services.agent_activation import PATH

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
        expect(row(23).get_by_role('button',name='Continuar')).to_be_enabled()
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
