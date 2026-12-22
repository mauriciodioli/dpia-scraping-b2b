"""PR B en el navegador: selección de negocios de DPIA Business en «Operación diaria».

Business se simula con rutas de Playwright; no hay red ni despliegue. Cubre:
- varios negocios del mismo usuario con datos separados (sin mezclar),
- indisponibilidad de Business sin volver a la plantilla de call center,
- elegir un negocio no carga micrositios de otro negocio (Diseño completo: pendiente de prueba en navegador).
"""
import json
from pathlib import Path

from routes.office_routes import office_bp  # noqa: F401  (ensures the blueprint imports)

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'src/static'

NEGOCIOS = [
    {'publicacion_id': 101, 'titulo': 'Taller Norte', 'tiene_micrositio': True},
    {'publicacion_id': 102, 'titulo': 'Tienda Sur', 'tiene_micrositio': False},
]
DATOS = {
    101: {'caps': {'catalogo': {'disponible': True, 'cantidad': 7, 'hay_mas': False}},
          'alertas': [{'titulo': 'Stock bajo Taller Norte', 'gravedad': 'alta'}], 'ops': []},
    102: {'caps': {'catalogo': {'disponible': False, 'cantidad': 0, 'hay_mas': False}},
          'alertas': [], 'ops': []},
}


def office_html():
    from flask import Flask
    from routes.office_routes import office_bp as blueprint

    app = Flask(__name__, template_folder=str(ROOT / 'src/templates'), static_folder=str(STATIC))
    app.config.update(TESTING=True, SECRET_KEY='test')
    app.register_blueprint(blueprint)
    client = app.test_client()
    return client.get('/oficina').get_data(as_text=True), client.get('/api/oficina/catalogo').get_data(as_text=True)


def run(scenario, business='ok', slow=False, rejected=None):
    import time

    def page_wait():
        time.sleep(1)

    from shutil import which
    from playwright.sync_api import sync_playwright

    html, catalog = office_html()
    seen = []

    def api(route):
        url = route.request.url
        if url.endswith('/oficina'):
            return route.fulfill(content_type='text/html', body=html)
        if '/static/' in url:
            return route.fulfill(path=str(STATIC / url.split('/static/')[1].split('?')[0]))
        if '/api/oficina/catalogo' in url:
            return route.fulfill(content_type='application/json', body=catalog)
        if '/api/oficina/configuracion?publicacion_id=' in url:
            pid = int(url.split('publicacion_id=')[1])
            if pid == 101 and slow:
                page_wait()
            return route.fulfill(content_type='application/json', body=json.dumps({'success': True, 'office': {
                'business_type': 'negocio', 'saved': pid == 101, 'revision': 1, 'rooms': [
                    {'key': 'ventas', 'name': f'Ventas {pid}', 'role': 'ventas', 'skills': []}]}}))
        if '/api/oficina/configuracion' in url:
            return route.fulfill(content_type='application/json', body=json.dumps(
                {'office': {'business_type': 'call_center', 'saved': True, 'revision': 1, 'rooms': [
                    {'key': 'recepcion', 'name': 'Recepción', 'role': 'recepcion', 'skills': []}]}}))
        if '/api/oficina/actividad' in url:
            return route.fulfill(content_type='application/json', body=json.dumps({'events': [], 'totals_24h': {}}))
        if '/api/oficina/micrositio' in url:
            pid = int(url.split('publicacion_id=')[1].split('&')[0])
            seen.append(('micrositio', pid))
            return route.fulfill(content_type='application/json', body=json.dumps({'success': True, 'publication_id': pid,
                'slug': f'negocio-{pid}', 'embed_url': f'http://b2b.test/embed/{pid}', 'editor_url': '#', 'public_url': '#'}))
        if '/embed/' in url:
            return route.fulfill(content_type='text/html', body='<p>embed</p>')
        if url.endswith('/api/oficina/negocios'):
            if business == 'unavailable':
                return route.fulfill(status=503, content_type='application/json', body='{"success":false,"error":"business_unavailable"}')
            return route.fulfill(content_type='application/json', body=json.dumps({'success': True, 'negocios': NEGOCIOS}))
        if '/api/oficina/negocios/' in url:
            pid = int(url.split('/api/oficina/negocios/')[1].split('/')[0])
            seen.append(('negocio', pid))
            datos = DATOS[pid]
            if '/salas/' in url and rejected and rejected.get('status'):
                return route.fulfill(status=rejected['status'], content_type='application/json', body='{"success":false,"error":"negocio_no_encontrado"}')
            if '/salas/' in url:
                fuentes = {'business': {'estado': 'disponible', 'monedas': ['MXN'], 'datos': {
                    'productos': {'total': pid, 'publicados': pid}, 'recursos_activos': 0,
                    'alertas_abiertas': {'cantidad': 0}}}, 'bot421': {'estado': 'error', 'error': 'bot421_unavailable'}}
                return route.fulfill(content_type='application/json', body=json.dumps(
                    {'success': True, 'publicacion_id': pid, 'fuentes': fuentes}))
            if url.endswith('/capacidades'):
                return route.fulfill(content_type='application/json', body=json.dumps({'success': True, 'publicacion_id': pid, 'capacidades': datos['caps']}))
            if '/alertas' in url:
                return route.fulfill(content_type='application/json', body=json.dumps({'success': True, 'alertas': datos['alertas']}))
            return route.fulfill(content_type='application/json', body=json.dumps({'success': True, 'operaciones': datos['ops']}))
        return route.fulfill(status=404, body='')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page(viewport={'width': 1280, 'height': 860})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('http://b2b.test/**', api)
        page.goto('http://b2b.test/oficina')
        try:
            scenario(page, seen)
        finally:
            browser.close()
        assert not errors, errors


def multiple_businesses_stay_isolated(page, seen):
    from playwright.sync_api import expect
    expect(page.locator('#businessSelect')).to_be_enabled()
    page.locator('#businessSelect').select_option('101')
    expect(page.locator('#bizAlerts')).to_contain_text('Stock bajo Taller Norte')
    page.locator('#businessSelect').select_option('102')
    expect(page.locator('#bizAlerts')).to_contain_text('Sin alertas abiertas')
    expect(page.locator('#bizAlerts')).not_to_contain_text('Stock bajo Taller Norte')
    expect(page.locator('#bizCaps')).to_contain_text('Sin registros todavía')
    assert ('negocio', 101) in seen and ('negocio', 102) in seen


def unavailable_business_keeps_no_call_center_fallback(page, seen):
    from playwright.sync_api import expect
    expect(page.locator('#businessRetry')).to_be_visible()
    expect(page.locator('#businessStatus')).to_contain_text('No pudimos consultar tus negocios')
    expect(page.locator('#roomDetail')).to_be_hidden()
    assert not any(kind == 'negocio' for kind, _ in seen)


def selecting_a_business_never_loads_another_micrositio(page, seen):
    # Abrir la sala de Diseño (canvas) no tiene selector en el DOM: aquí se comprueba solo que
    # elegir un negocio no dispara micrositios de otro negocio. El recorrido completo queda pendiente.
    from playwright.sync_api import expect
    expect(page.locator('#businessSelect')).to_be_enabled()
    page.locator('#businessSelect').select_option('102')
    expect(page.locator('#bizCaps')).to_contain_text('Sin registros todavía')
    page.locator('#businessSelect').select_option('101')
    expect(page.locator('#bizCaps')).to_contain_text('Productos del catálogo')
    assert not any(kind == 'micrositio' and pid != 101 for kind, pid in seen)


def switching_quickly_discards_the_previous_office(page, seen):
    from playwright.sync_api import expect
    expect(page.locator('#businessSelect')).to_be_enabled()
    page.locator('#businessSelect').select_option('101')
    page.locator('#businessSelect').select_option('102')
    expect(page.locator('#businessStatus')).to_contain_text('Tienda Sur todavía no tiene una oficina guardada')
    page.wait_for_timeout(1500)
    expect(page.locator('#roomsEditor input').first).to_have_value('Ventas 102')
    expect(page.locator('#bizIndicators')).to_contain_text('102')
    expect(page.locator('#bizIndicators')).to_contain_text('No disponible')
    expect(page.locator('.of-metrics')).to_be_hidden()
    page.locator('#demoToggle').click()
    expect(page.locator('#bizIndicators')).to_be_hidden()
    page.reload()
    expect(page.locator('#businessSelect')).to_have_value('102')


def test_a_rejected_business_clears_everything_already_shown():
    from playwright.sync_api import expect
    rejected = {}

    def scenario(page, seen):
        page.locator('#businessSelect').select_option('101')
        expect(page.locator('#bizIndicators')).to_contain_text('101')
        expect(page.locator('#bizAlerts')).to_contain_text('Stock bajo Taller Norte')
        for status in (404, 403):
            rejected['status'] = status
            page.locator('#businessSelect').select_option('102')
            page.locator('#businessSelect').select_option('101')
            expect(page.locator('#businessStatus')).to_contain_text('no está disponible para tu cuenta')
            page.wait_for_timeout(500)
            expect(page.locator('#bizIndicators')).to_be_hidden()
            expect(page.locator('#businessData')).to_be_hidden()
            expect(page.locator('#businessSave')).to_be_hidden()
            assert 'Stock bajo Taller Norte' not in page.locator('body').inner_html()
        rejected.clear()
        page.locator('#businessRetry').click()
        expect(page.locator('#bizIndicators')).to_contain_text('101')

    run(scenario, rejected=rejected)


def test_switching_quickly_discards_the_previous_office():
    run(switching_quickly_discards_the_previous_office, slow=True)


def test_multiple_businesses_stay_isolated():
    run(multiple_businesses_stay_isolated)


def test_unavailable_business_keeps_no_call_center_fallback():
    run(unavailable_business_keeps_no_call_center_fallback, business='unavailable')


def test_selecting_a_business_never_loads_another_micrositio():
    run(selecting_a_business_never_loads_another_micrositio)


if __name__ == '__main__':
    run(multiple_businesses_stay_isolated)
    run(unavailable_business_keeps_no_call_center_fallback, business='unavailable')
    run(selecting_a_business_never_loads_another_micrositio)
    print('ok')
