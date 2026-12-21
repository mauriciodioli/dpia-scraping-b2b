"""Oficina IA en modo «Armado del negocio».

- Las etapas y tareas de business-plan.js son las mismas que muestra
  «Preparando tu negocio» (intent-chat-gate.js).
- La oficina arma una sala por etapa con el plan real, reparte las fichas desde
  Recepción y la computadora de cada sala lista sus operaciones con los mismos
  controles de continuar y reintentar del modal.
"""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'src/static'
SCHEDULE = '57a74b01-8e37-4153-b76d-9aa6c3d42be2'


def plan_module():
    script = (STATIC / 'business-plan.js').read_text()
    out = subprocess.run(['node', '-e', 'const window={};' + script + ';console.log(JSON.stringify(window.DPIABusinessPlan.stages))'],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_office_plan_matches_the_business_modal():
    gate = (STATIC / 'intent-chat-gate.js').read_text()
    names = json.loads(re.search(r'const businessStageNames=(\[.*?\]);', gate).group(1))
    labels = json.loads(re.search(r'const businessStages=(\[\[.*?\]\]);', gate).group(1))
    stage_two = [(int(i), text) for i, text in re.findall(r"\[(\d+),'([^']*)'\]", re.search(r'const stageTwo = \[(.*?)\n \];', gate, re.S).group(1))]
    stages = plan_module()
    assert [s['name'] for s in stages] == names
    index = 0
    for position, stage in enumerate(stages):
        expected = stage_two if position == 1 else [(index + offset + 1, text) for offset, text in enumerate(labels[position])]
        index += len(labels[position])
        assert [tuple(op) for op in stage['operations']] == expected
    ids = [op[0] for stage in stages for op in stage['operations']]
    assert sorted(ids) == list(range(1, 37))
    # Cada tarea está en una sola área (sala), con la etiqueta del plan.
    script = (STATIC / 'business-plan.js').read_text()
    areas = json.loads(subprocess.run(['node', '-e', 'const window={};' + script + ';console.log(JSON.stringify(window.DPIABusinessPlan.areas))'],
                                      capture_output=True, text=True, check=True).stdout)
    labels = {op[0]: op[1] for stage in stages for op in stage['operations']}
    in_areas = [tuple(op) for area in areas for op in area['operations']]
    assert sorted(op[0] for op in in_areas) == list(range(1, 37))
    assert all(labels[i] == label for i, label in in_areas)


def office_html():
    from flask import Flask
    from routes.office_routes import office_bp

    app = Flask(__name__, template_folder=str(ROOT / 'src/templates'), static_folder=str(STATIC))
    app.config.update(TESTING=True, SECRET_KEY='test')
    app.register_blueprint(office_bp)
    client = app.test_client()
    return client.get('/oficina').get_data(as_text=True), client.get('/api/oficina/catalogo').get_data(as_text=True)


def test_build_mode_shows_the_real_plan_and_continues_operations():
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    html, catalog = office_html()
    office = {'office': {'business_type': 'tienda', 'saved': True, 'revision': 1, 'rooms': [
        {'key': 'recepcion', 'name': 'Recepción', 'role': 'recepcion', 'skills': []},
        {'key': 'ventas', 'name': 'Ventas', 'role': 'ventas', 'skills': []}]}}
    plan = {'schedule': {'id': SCHEDULE}, 'job': {'state': 'RUNNING'}, 'tasks': [], 'operations': {
        '1': {'state': 'COMPLETED', 'text': 'Objetivo interpretado'},
        '2': {'state': 'RUNNING'},
        '13': {'state': 'COMPLETED', 'text': '{"publication_id":1521}'},
        '18': {'state': 'FAILED', 'error': 'business_budget_unverified', 'can_continue': True, 'continuation_supported': True},
        '12': {'state': 'REVIEWING', 'needs_payment_setup': True,
               'configure_url': 'https://dpia.site/p/empanadas-del-horno/administrar#micro-payment-editor'},
        '10': {'state': 'PENDING', 'can_continue': True,
               'publication': {'publication_id': 1521, 'url': 'https://dpia.site/publicacion/1521'}},
    }}
    posts = []

    def api(route):
        request = route.request
        url = request.url
        if url.endswith('/oficina'):
            return route.fulfill(content_type='text/html', body=html)
        if '/static/' in url:
            name = url.split('/static/')[1].split('?')[0]
            return route.fulfill(path=str(STATIC / name))
        if '/api/oficina/catalogo' in url:
            return route.fulfill(content_type='application/json', body=catalog)
        if '/api/oficina/configuracion' in url:
            return route.fulfill(content_type='application/json', body=json.dumps(office))
        if '/api/oficina/micrositio' in url:
            assert 'publicacion_id=1521' in url
            return route.fulfill(content_type='application/json', body=json.dumps({
                'success': True, 'publication_id': 1521, 'slug': 'empanadas-del-horno',
                'embed_url': 'http://b2b.test/embed/empanadas-del-horno',
                'editor_url': 'https://dpia.site/p/empanadas-del-horno/administrar',
                'public_url': 'https://dpia.site/p/empanadas-del-horno'}))
        if '/embed/' in url:
            return route.fulfill(content_type='text/html', body='<h1>Empanadas del Horno</h1>')
        if '/api/oficina/actividad' in url:
            return route.fulfill(content_type='application/json', body=json.dumps({'events': [], 'totals_24h': {}}))
        if '/api/consultas/negocio/progreso' in url:
            if request.method == 'POST':
                posts.append((request.headers.get('x-dpia-action'), json.loads(request.post_data)))
                plan['operations']['18'] = {'state': 'RUNNING', 'can_continue': False}
            return route.fulfill(content_type='application/json', body=json.dumps({'business': plan}))
        return route.fulfill(status=404, body='')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page(viewport={'width': 1280, 'height': 860})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error) + ' ' + str(error.stack)[:400]))
        page.route('http://b2b.test/**', api)
        page.goto('http://b2b.test/oficina')

        switch = page.locator('#modeSwitch')
        expect(switch).to_be_visible()
        expect(switch.get_by_role('button', name='Armado del negocio')).to_have_attribute('aria-pressed', 'true')
        expect(page.locator('#modeBadge')).to_have_text('En vivo')
        expect(page.locator('#demoToggle')).to_be_hidden()
        expect(page.locator('#tabSetup')).to_be_hidden()
        # Pizarra: 2 listas, 2 en curso, 1 con error y 3 esperan una acción del usuario
        # (reintentar la 18, confirmar el micrositio —la 10— y configurar los pagos del carrito, la 12).
        expect(page.locator('#mContacts')).to_have_text('2')
        expect(page.locator('#mSales')).to_have_text('2')
        expect(page.locator('#mPayments')).to_have_text('1')
        expect(page.locator('#mAlerts')).to_have_text('3')
        # La misma barra de completitud del modal «Preparando tu negocio», ahora en la Oficina IA.
        expect(page.locator('#buildProgress')).to_be_visible()
        expect(page.locator('#buildProgressText')).to_have_text(
            '2/36 listas (6%) · 2 en curso · 1 con error · 3 esperan tu acción')
        assert page.locator('#buildProgressFill').evaluate('node => node.style.width') == '6%'
        expect(page.locator('#feed')).to_contain_text('2 de 36 tareas listas')
        page.locator('#showBoard').click()
        board = page.locator('#taskBoard')
        expect(board.locator('.kan-card')).to_have_count(36)
        expect(board.locator('[data-group="pending"] .kan-card')).to_have_count(31)
        expect(board.locator('[data-group="error"] [data-id="18"]')).to_be_visible()
        page.screenshot(path='/tmp/office-kanban.png')
        page.locator('#boardRoom').select_option('presupuestos')
        expect(board.locator('.kan-card')).to_have_count(2)
        board.locator('[data-id="18"]').click()
        expect(page.locator('#pcView [data-operation="18"]')).to_be_focused()
        page.locator('#pcClose').click()
        page.locator('#backToMap').click()
        expect(board).to_be_hidden()
        page.wait_for_timeout(500)
        page.screenshot(path='/tmp/office-build.png')

        pc = page.locator('#pcModal')

        def open_pc(title):
            page.evaluate("""(title) => { const c = document.getElementById('officeCanvas'); c.focus();
              for (let i = 0; i < 9; i++) { c.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight'}));
                c.dispatchEvent(new KeyboardEvent('keydown', {key: 'c'}));
                if (document.getElementById('pcTitle').textContent.startsWith(title)) return;
                document.getElementById('pcClose').click(); } }""", title)
            expect(pc.locator('#pcTitle')).to_contain_text(title)

        # Recepción: solo lo que necesita al usuario, con su botón; la cola aparte.
        open_pc('Recepción')
        expect(pc.locator('#pcTitle')).to_have_text('Recepción — lo que necesita de vos')
        # El botón de maximizar agranda la pantalla de la computadora, en cualquier sala.
        maximize = page.locator('#pcMaximize')
        expect(maximize).to_have_attribute('aria-pressed', 'false')
        maximize.click()
        expect(page.locator('dialog.pc.pc-max')).to_have_count(1)
        expect(maximize).to_have_attribute('aria-pressed', 'true')
        maximize.click()
        expect(page.locator('dialog.pc.pc-max')).to_have_count(0)
        expect(pc.locator('.pc-task')).to_have_count(3)
        assert pc.locator('.pc-task').evaluate_all('n => n.map(x => x.dataset.operation)') == ['10', '12', '18']
        # El carrito abre el mismo aviso de medios de pago que el modal de creación.
        pc.locator('.pc-task[data-operation="12"]').get_by_role('button', name='Configurar pagos').click()
        pay = page.locator('dialog.of-pay')
        expect(pay.get_by_role('heading', name='Configurá el tipo de pago')).to_be_visible()
        expect(pay.get_by_role('link', name='Abrir medios de pago del micrositio')).to_have_attribute('href', 'https://dpia.site/p/empanadas-del-horno/administrar#micro-payment-editor')
        pay.get_by_role('button', name='Cerrar').click()
        expect(pay).to_have_count(0)
        expect(pc.locator('.pc-task[data-operation="18"]').get_by_role('button', name='Reintentar')).to_be_visible()
        expect(pc.locator('.pc-queue summary')).to_contain_text('tareas esperan turno')
        page.locator('#pcClose').click()

        # Sala de Presupuestos: pizarra por estado, en el orden del plan.
        open_pc('Precios y presupuestos')
        expect(pc.locator('.pc-lane[data-group="error"] [data-operation="18"]')).to_contain_text('business_budget_unverified')
        expect(pc.locator('.pc-lane[data-group="error"] [data-operation="18"]').get_by_role('button', name='Reintentar')).to_be_visible()
        assert pc.locator('.pc-lane[data-group="pending"] .pc-mini').evaluate_all('n => n.map(x => x.dataset.operation)') == ['16']
        page.screenshot(path='/tmp/office-stage-board.png')
        pc.locator('#pcApps').get_by_role('tab', name='Operaciones').click()
        expect(pc.locator('.pc-task')).to_have_count(2)
        budget = pc.locator('[data-operation="18"]')
        expect(budget).to_contain_text('business_budget_unverified')
        budget.get_by_role('button', name='Reintentar').click()
        expect(budget).to_have_attribute('data-group', 'active')
        assert posts == [('continue-operation', {'schedule_id': SCHEDULE, 'operation_id': 18})]
        expect(page.locator('#feed')).to_contain_text('#18 Preparar presupuestos comerciales y ganancias estimadas')
        page.screenshot(path='/tmp/office-build-pc.png')
        page.locator('#pcClose').click()

        # Ventas: el carrito muestra el mismo botón de medios de pago.
        open_pc('Ventas y cobros')
        expect(pc.locator('.pc-lane [data-operation="12"]').get_by_role('button', name='Configurar pagos')).to_be_visible()
        page.locator('#pcClose').click()

        # Compras: lo de proveedores e insumos, con el resultado de la 13.
        open_pc('Productos y compras')
        expect(pc.locator('.pc-lane[data-group="done"] [data-operation="13"]')).to_be_visible()
        assert pc.locator('.pc-lane[data-group="pending"] .pc-mini').evaluate_all('n => n.map(x => x.dataset.operation)') == ['7', '8', '15', '26', '27', '28']
        pc.locator('#pcApps').get_by_role('tab', name='Operaciones').click()
        done = pc.locator('[data-operation="13"]')
        done.get_by_text('Ver resultado').click()
        expect(done.locator('pre')).to_have_text('{"publication_id":1521}')
        page.locator('#pcClose').click()

        page.locator('#showBoard').click()
        expect(board.locator('[data-group="active"] [data-id="18"]')).to_be_visible()
        expect(board.locator('[data-id="18"]')).to_have_count(1)
        plan['operations']['18'] = {'state': 'WAITING_DEPENDENCY'}
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        expect(board.locator('[data-group="waiting"] [data-id="18"]')).to_be_visible(timeout=9000)
        page.set_viewport_size({'width': 390, 'height': 820})
        expect(board.locator('#boardRoom')).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.locator('#backToMap').click()
        page.set_viewport_size({'width': 1280, 'height': 860})

        # Diseño: el micrositio en la compu (vista embebida) y los botones a Bot 421.
        open_pc('Diseño y micrositio')
        expect(pc.locator('#pcApps [aria-selected="true"]')).to_have_text('Micrositio')
        frame = pc.locator('iframe.pc-site-frame')
        expect(frame).to_have_attribute('src', 'http://b2b.test/embed/empanadas-del-horno')
        expect(frame).to_have_attribute('sandbox', 'allow-popups allow-popups-to-escape-sandbox')
        expect(page.frame_locator('iframe.pc-site-frame').get_by_text('Empanadas del Horno')).to_be_visible()
        editor = pc.get_by_role('link', name='Abrir el editor')
        expect(editor).to_have_attribute('href', 'https://dpia.site/p/empanadas-del-horno/administrar')
        expect(editor).to_have_attribute('target', '_blank')
        page.screenshot(path='/tmp/office-design-site.png')
        # El micrositio (10) no se continúa desde la oficina: se abre el modal.
        pc.locator('#pcApps').get_by_role('tab', name='Pizarra').click()
        site = pc.locator('[data-operation="10"]')
        expect(site.get_by_role('link', name='Abrir en «Preparando tu negocio»')).to_have_attribute('href', f'/?office_plan=1&business_schedule={SCHEDULE}#agentPage')
        expect(site.get_by_role('button', name='Continuar')).to_have_count(0)
        # El orden es el del plan (34 y 35 antes que 10), no el numérico.
        assert pc.locator('.pc-lane[data-group="pending"] .pc-mini').evaluate_all('n => n.map(x => x.dataset.operation)') == ['9', '34', '35', '10', '36', '11']
        page.locator('#pcClose').click()

        # La pizarra de la pared de cada sala abre su computadora en la vista Pizarra,
        # tanto en 3D (si el navegador tiene WebGL) como en 2D.
        def board_point(name):
            return page.evaluate("""(name) => {
              const c = document.getElementById('officeCanvas'), r = c.getBoundingClientRect();
              for (let y = r.top + 6; y < r.bottom - 6; y += 6) for (let x = r.left + 6; x < r.right - 6; x += 6) {
                c.dispatchEvent(new MouseEvent('mousemove', {clientX: x, clientY: y, bubbles: true}));
                if (c.title === 'Abrir la pizarra de ' + name) return [x, y];
              }
              return null; }""", name)

        def open_board(name):
            target = None
            for _ in range(6):
                target = board_point(name)
                if target:
                    break
                page.wait_for_timeout(300)
            assert target, 'No se encontró la pizarra de ' + name
            page.mouse.click(*target)

        tools = page.locator('#sceneMode')
        views = ['3D', '2D'] if tools.is_visible() and tools.inner_text() == 'Ver 2D' else ['2D']
        for view in views:
            if view == '2D' and tools.is_visible() and tools.inner_text() == 'Ver 2D':
                tools.click()
            open_board('Marketing')
            expect(pc.locator('#pcTitle')).to_have_text('Marketing')
            expect(pc.locator('#pcApps [aria-selected="true"]')).to_have_text('Pizarra')
            expect(pc.locator('.pc-lane[data-group="pending"] .pc-mini')).to_have_count(7)
            page.screenshot(path='/tmp/office-room-board.png')
            page.locator('#pcClose').click()
            page.screenshot(path=f'/tmp/office-walls-{view}.png')

        # Vuelta a la operación diaria: la oficina guardada del usuario.
        switch.get_by_role('button', name='Operación diaria').click()
        expect(switch.get_by_role('button', name='Operación diaria')).to_have_attribute('aria-pressed', 'true')
        expect(page.locator('#demoToggle')).to_be_visible()
        expect(page.locator('#tabSetup')).to_be_visible()
        # Con un negocio creado, la oficina diaria suma la sala de Diseño con el micrositio.
        open_board('Diseño')
        expect(pc.locator('#pcApps [aria-selected="true"]')).to_have_text('Pizarra')
        pc.locator('#pcApps').get_by_role('tab', name='Micrositio').click()
        expect(pc.locator('iframe.pc-site-frame')).to_have_attribute('src', 'http://b2b.test/embed/empanadas-del-horno')
        expect(pc.get_by_text('Del armado')).to_have_count(0)
        pc.locator('#pcApps').get_by_role('tab', name='Pizarra').click()
        expect(pc.get_by_text('Del armado: tareas de diseño y micrositio')).to_be_visible()
        page.locator('#pcClose').click()
        # Operación diaria de Ventas: solo lo que todavía necesita al usuario para
        # poder operar (p.ej. configurar pagos), no el checklist completo del armado.
        open_board('Ventas')
        expect(pc.get_by_text('Para operar: pendiente de vos')).to_be_visible()
        expect(pc.locator('.pc-day-build [data-operation="12"]')).to_be_visible()
        expect(pc.locator('.pc-day-build [data-operation="12"]').get_by_role('button', name='Configurar pagos')).to_be_visible()
        expect(pc.locator('.pc-day-build [data-operation="16"]')).to_have_count(0)
        expect(pc.locator('.pc-day-build [data-operation="18"]')).to_have_count(0)
        page.locator('#pcClose').click()
        # En la operación diaria cada sala también tiene su pizarra y abre su computadora.
        page.screenshot(path='/tmp/office-daily.png')
        open_board('Recepción')
        expect(pc.locator('#pcTitle')).to_have_text('Recepción')
        expect(pc.locator('#pcApps [aria-selected="true"]')).to_have_text('Pizarra')
        expect(pc.locator('.pc-day-lanes .pc-lane')).to_have_count(4)
        # Sin datos reales: lo explica y ofrece la demostración; abajo, lo del armado que necesita al usuario.
        expect(pc.get_by_text('Del armado: lo que necesita de vos')).to_be_visible()
        expect(pc.locator('.pc-day-build [data-operation="10"]')).to_be_visible()
        pc.get_by_role('button', name='Ver la demostración').click()
        expect(pc.locator('.pc-day-lanes .pc-mini').first).to_be_visible(timeout=8000)
        page.wait_for_timeout(2500)
        page.screenshot(path='/tmp/office-day-board.png')
        page.locator('#pcClose').click()
        assert errors == []
        browser.close()


def test_without_a_business_the_office_stays_as_before():
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    html, catalog = office_html()

    def api(route):
        url = route.request.url
        if url.endswith('/oficina'):
            return route.fulfill(content_type='text/html', body=html)
        if '/static/' in url:
            return route.fulfill(path=str(STATIC / url.split('/static/')[1].split('?')[0]))
        if '/api/oficina/catalogo' in url:
            return route.fulfill(content_type='application/json', body=catalog)
        if '/api/consultas/negocio/progreso' in url:
            return route.fulfill(status=401, content_type='application/json', body='{"error":"session_required"}')
        return route.fulfill(status=401, content_type='application/json', body='{}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error) + ' ' + str(error.stack)[:400]))
        page.route('http://b2b.test/**', api)
        page.goto('http://b2b.test/oficina')
        expect(page.locator('#modeBadge')).to_have_text('Demostración')
        page.wait_for_timeout(800)
        expect(page.locator('#modeSwitch')).to_be_visible()
        page.locator('#showBoard').click()
        expect(page.locator('#taskBoard')).to_be_visible()
        expect(page.locator('.kan-card')).to_have_count(36)
        expect(page.locator('#modeBadge')).to_have_text('Demostración')
        page.locator('.kan-card[data-id="18"]').click()
        expect(page.locator('#pcView .pc-task-actions button, #pcView .pc-task-actions a')).to_have_count(0)
        page.locator('#pcClose').click()
        expect(page.locator('[data-group="waiting"] .kan-card[data-id="2"]')).to_have_count(1, timeout=8000)
        page.locator('[data-mode="operacion"]').click()
        expect(page.locator('#taskBoard')).to_be_hidden()
        expect(page.locator('#showBoard')).to_be_visible()
        assert errors == []
        browser.close()


def test_walkthrough_and_room_navigation():
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    html, catalog = office_html()

    # Oficina guardada con seis salas y sin plan de negocio disponible.
    rooms = json.loads(catalog)['presets']['call_center']
    rooms.append(dict(key='soporte', name='Nueva sala', role='soporte', skills=['responder_faq']))

    def api(route):
        url = route.request.url
        if url.endswith('/oficina'):
            return route.fulfill(content_type='text/html', body=html)
        if '/static/' in url:
            return route.fulfill(path=str(STATIC / url.split('/static/')[1].split('?')[0]))
        if '/api/oficina/ventas' in url:
            if route.request.method == 'PATCH':
                return route.fulfill(json={'box': route.request.post_data_json})
            totals = dict(sales=1, amount=350, priced=1, unassigned=0)
            box = dict(key='box_centro', seller='Ana', point='Centro', actions=1, **totals)
            event = dict(id=1, kind='venta', summary='Venta presencial', amount=350,
                         key=box['key'], at='2026-12-21T11:00:00Z')
            return route.fulfill(json=dict(boxes=[box], totals=totals, events=[event],
                                           day='2026-12-21', zone='UTC'))
        if '/api/oficina/configuracion' in url:
            return route.fulfill(json={'office': dict(business_type='call_center', rooms=rooms, revision=1, saved=True)})
        if '/api/oficina/catalogo' in url:
            return route.fulfill(content_type='application/json', body=catalog)
        return route.fulfill(status=401, content_type='application/json', body='{}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'), args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(viewport={'width': 1400, 'height': 910}, reduced_motion='reduce')
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('http://b2b.test/**', api)
        page.goto('http://b2b.test/oficina')
        page.locator('#walkStart').click()
        expect(page.locator('#walkArea option')).to_have_count(8)
        expect(page.locator('#walkArea option[value="diseno"]')).to_have_text('Diseño')
        expect(page.locator('#walkArea option[value="soporte"]')).to_have_text('Nueva sala')
        panel = page.locator('#walkPanel')
        expect(panel).to_be_visible()
        panel.click(position={'x': 155, 'y': 355})
        expect(page.locator('#walkTitle')).to_have_text('Recepción')
        page.locator('#walkBoard').click()
        expect(page.locator('#pcApps [aria-selected="true"]')).to_have_text('Pizarra')
        page.locator('#pcClose').click()
        page.locator('#walkExit').click()
        page.locator('#walkNext').click()
        expect(page.locator('#walkLevel')).to_contain_text('2 /')
        # El cartel de la puerta también debe responder si Ventas falla.
        page.route('**/api/oficina/ventas*', lambda route: route.fulfill(status=404))
        page.set_viewport_size({'width': 2048, 'height': 983})
        page.locator('#walkArea').select_option('ventas')
        expect(page.locator('#salesBadge')).to_have_text('Ventas · Reintentar')
        panel.click(position={'x': 1260, 'y': 275})
        expect(page.locator('#salesRetry')).to_be_visible()
        page.unroute('**/api/oficina/ventas*')
        page.locator('#salesRetry').click()
        expect(page.locator('#salesReturn')).to_be_visible()
        panel.click(position={'x': 615, 'y': 191})
        expect(page.locator('#sellerEdit')).to_be_visible()
        expect(page.locator('#sellerPoint')).to_contain_text('Sin horario')
        page.locator('#sellerCancel').click()
        panel.click(position={'x': 430, 'y': 191})
        expect(page.locator('#walkTitle')).to_contain_text('Ana')
        panel.click(position={'x': 680, 'y': 310})
        expect(page.locator('#sellerName')).to_have_value('Ana')
        page.locator('#sellerName').fill('María Díaz')
        page.locator('#sellerDays input[type=checkbox]').first.check()
        page.get_by_label('Apertura · Lunes').fill('22:00')
        page.get_by_label('Cierre · Lunes').fill('02:00')
        page.locator('#sellerEdit button[type=submit]').click()
        expect(page.locator('#walkTitle')).to_contain_text('María Díaz')
        expect(page.locator('#walkArea option[value="box_centro"]')).to_contain_text('María Díaz')
        page.locator('#walkTitle button').click()
        expect(page.get_by_label('Apertura · Lunes')).to_have_value('22:00')
        page.locator('#sellerCancel').click()
        panel.click(position={'x': 1100, 'y': 365})
        expect(page.locator('#pcModal')).to_be_visible()
        expect(page.locator('#pcTitle')).to_have_text('Ventas')
        page.locator('#pcClose').click()
        panel.click(position={'x': 875, 'y': 312})
        expect(page.locator('#salesDialog')).to_contain_text('Venta presencial')
        page.locator('#salesDialog header button').click()
        page.locator('#salesReturn').click()
        page.set_viewport_size({'width': 390, 'height': 820})
        page.locator('#walkArea').select_option(index=2)
        expect(page.locator('#walkTitle')).to_have_text('Ventas')
        page.locator('#salesDoor').click()
        expect(page.locator('#walkArea option[value="box_centro"]')).to_contain_text('Ana')
        page.locator('#walkArea').select_option('box_centro')
        page.locator('#walkComputer').click()
        expect(page.locator('#salesDialog')).to_contain_text('Venta presencial')
        expect(page.locator('#salesStats')).to_contain_text('350')
        page.locator('#salesDialog header button').click()
        page.locator('#salesReturn').click()
        expect(page.locator('#walkTitle')).to_have_text('Ventas')
        page.locator('#walkExit').click()
        expect(page.locator('#walkLevel')).to_contain_text('1 /')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.locator('#walkArea').select_option('diseno')
        page.locator('#walkComputer').click()
        expect(page.locator('#pcTitle')).to_have_text('Diseño')
        page.locator('#pcApps [data-view="site"]').click()
        expect(page.locator('#pcView')).to_contain_text('Cuando crees tu negocio')
        page.locator('#pcClose').click()
        page.locator('#walkMap').click()
        expect(panel).to_be_hidden()
        assert errors == []
        browser.close()


def test_mobile_walkthrough_stays_fixed():
    """En el celular, deslizar en el pasillo no puede correr la página ni esconder «Ver plano»."""
    from shutil import which
    from playwright.sync_api import expect, sync_playwright

    html, catalog = office_html()

    def api(route):
        url = route.request.url
        if url.endswith('/oficina'):
            return route.fulfill(content_type='text/html', body=html)
        if '/static/' in url:
            return route.fulfill(path=str(STATIC / url.split('/static/')[1].split('?')[0]))
        if '/api/oficina/catalogo' in url:
            return route.fulfill(content_type='application/json', body=catalog)
        return route.fulfill(status=401, content_type='application/json', body='{}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'), args=['--enable-unsafe-swiftshader'])
        context = browser.new_context(viewport={'width': 390, 'height': 720}, has_touch=True, is_mobile=True,
                                      reduced_motion='reduce')
        page = context.new_page()
        page.route('http://b2b.test/**', api)
        page.goto('http://b2b.test/oficina')
        page.locator('#walkStart').click()
        expect(page.locator('#walkPanel')).to_be_visible()
        touch = context.new_cdp_session(page)

        def swipe(y, distance):
            def send(kind, *points):
                touch.send('Input.dispatchTouchEvent', dict(type=kind, touchPoints=list(points)))
            send('touchStart', dict(x=195, y=y))
            for step in range(1, 16):
                send('touchMove', dict(x=195, y=y + distance * step / 15))
                page.wait_for_timeout(16)
            send('touchEnd')
            page.wait_for_timeout(400)

        # Desde el borde inferior (donde estaba el menú) hacia arriba y después hacia abajo sobre el pasillo.
        for y, distance in ((680, -300), (250, 300)):
            swipe(y, distance)
            expect(page.locator('#walkMap')).to_be_in_viewport(ratio=1)
            expect(page.locator('.walk-dock')).to_be_in_viewport(ratio=1)
        expect(page.locator('#nav')).to_be_hidden()
        page.locator('#walkMap').click()
        expect(page.locator('#walkPanel')).to_be_hidden()
        expect(page.locator('#nav')).to_be_visible()
        expect(page.locator('#sceneTools')).to_be_in_viewport()
        # Fuera del pasillo la página vuelve a desplazarse.
        before = page.evaluate('scrollY')
        swipe(600, -250)
        assert page.evaluate('scrollY') > before
        browser.close()
