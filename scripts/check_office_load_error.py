"""La oficina distingue «sin sesión» (demostración con acceso) de una falla del servidor (aviso y reintento)."""
import json
from shutil import which

import pytest
from playwright.sync_api import expect, sync_playwright

from check_office_build import STATIC, office_html

OFFICE = {'success': True, 'office': {'business_type': 'tienda', 'saved': True, 'revision': 1, 'rooms': [
    {'key': 'recepcion', 'name': 'Recepción', 'role': 'recepcion', 'skills': []}]}}


@pytest.fixture
def office():
    html, catalog = office_html()
    config = {'status': 200, 'catalog': 200}

    def api(route):
        url = route.request.url
        if url.endswith('/oficina'):
            return route.fulfill(content_type='text/html', body=html)
        if '/static/' in url:
            return route.fulfill(path=str(STATIC / url.split('/static/')[1].split('?')[0]))
        if '/api/oficina/catalogo' in url:
            return route.fulfill(status=config['catalog'], content_type='application/json', body=catalog)
        if '/api/oficina/configuracion' in url:
            if config['status'] is None:
                return route.abort()
            body = OFFICE if config['status'] == 200 else {'success': False}
            return route.fulfill(status=config['status'], content_type='application/json', body=json.dumps(body))
        if '/api/oficina/actividad' in url:
            return route.fulfill(content_type='application/json', body='{"events":[],"totals_24h":{}}')
        return route.fulfill(status=401, content_type='application/json', body='{}')

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which('chromium'))
        page = browser.new_page()
        page.route('http://b2b.test/**', api)
        yield page, config
        browser.close()


@pytest.mark.parametrize('status', [500, 503, None])
def test_server_failure_is_never_shown_as_demo_and_can_be_retried(office, status):
    page, config = office
    config['status'] = status
    page.goto('http://b2b.test/oficina')
    expect(page.locator('#loadError')).to_be_visible()
    expect(page.locator('#modeBadge')).to_have_text('Sin conexión')
    for hidden in ('#demoBanner', '#demoToggle', '#loginLink', '.of-panel'):
        expect(page.locator(hidden)).to_be_hidden()
    config['status'] = 200
    page.locator('#loadRetry').click()
    expect(page.locator('#modeBadge')).to_have_text('En vivo')
    expect(page.locator('#loadError')).to_be_hidden()


def test_catalog_failure_shows_the_error(office):
    page, config = office
    config['catalog'] = 503
    page.goto('http://b2b.test/oficina')
    expect(page.locator('#loadError')).to_be_visible()


def test_without_session_the_demo_offers_login(office):
    page, config = office
    config['status'] = 401
    page.goto('http://b2b.test/oficina')
    expect(page.locator('#modeBadge')).to_have_text('Demostración')
    expect(page.locator('#loginLink')).to_be_visible()
    expect(page.locator('#loginLink')).to_have_attribute('href', '/#accountPage')
    expect(page.locator('#loadError')).to_be_hidden()


def test_with_session_nothing_changes(office):
    page, _ = office
    page.goto('http://b2b.test/oficina')
    expect(page.locator('#modeBadge')).to_have_text('En vivo')
    expect(page.locator('#loginLink')).to_be_hidden()
    expect(page.locator('#loadError')).to_be_hidden()
