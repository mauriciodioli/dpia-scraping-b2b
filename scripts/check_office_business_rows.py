"""Regresión de diseño de las filas Business; sin servidor ni base de datos.

Ejecutar: python scripts/check_office_business_rows.py
"""
from pathlib import Path
from shutil import which

from playwright.sync_api import sync_playwright

STATIC = Path(__file__).resolve().parents[1] / 'src/static'


def test_business_rows():
    source = (STATIC / 'oficina.js').read_text(encoding='utf-8')
    start = source.index('  function bizItem(')
    end = source.index('  function fechaCorta(', start)
    # Ejecuta el constructor real de filas con el mismo helper DOM que usa oficina.js.
    helper = """
      const el = (tag, cls, text) => {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text != null) node.textContent = text;
        return node;
      };
    """
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=which('chromium'))
        try:
            page = browser.new_page(viewport={'width': 1280, 'height': 800})
            page.set_content("""<aside class="of-panel" style="width:320px">
                <div id="businessData">
                  <h4>Capacidades</h4><ul id="bizCaps" class="of-feed"></ul>
                  <h4>Alertas abiertas</h4><ul id="bizAlerts" class="of-feed"></ul>
                  <h4>Operaciones recientes</h4><ul id="bizOps" class="of-feed"></ul>
                </div>
                <ul id="feed" class="of-feed">
                  <li><i></i><div>Actividad</div><time>15:00</time></li>
                </ul>
                </aside>""")
            page.add_style_tag(path=STATIC / 'oficina.css')
            page.evaluate("() => {" + helper + source[start:end] + """
                document.querySelector('#bizCaps').append(
                  bizItem('Productos del catálogo', 'Sin registros todavía'),
                  bizItem('Productos con historial de costos', '1034+'),
                  bizItem('Categorías', '0'),
                  bizItem('No pudimos consultar las capacidades de este negocio.'));
                document.querySelector('#bizAlerts').append(
                  bizItem('Incremento de precio', 'advertencia'));
                document.querySelector('#bizOps').append(
                  bizItem('Presupuesto', '19/12/26, 2:15 p. m.'),
                  bizItem('Inicialización de un negocio', '19/12/26, 9:19 a. m.'));
            }""")
            for width in (240, 280, 320, 400):
                page.locator('.of-panel').evaluate('(node, w) => node.style.width = w + "px"', width)
                rows = page.locator('#businessData li').evaluate_all("""rows => rows.map(row => {
                  const label = row.querySelector('span');
                  const value = row.querySelector('small');
                  if (!label) return {valid: false};
                  const a = label.getBoundingClientRect();
                  const b = value?.getBoundingClientRect();
                  const r = row.getBoundingClientRect();
                  return {valid: true, inside: a.left >= r.left && a.right <= r.right &&
                    (!b || (b.left >= r.left && b.right <= r.right)),
                    separated: !b || a.right < b.left,
                    noOverflow: row.scrollWidth <= row.clientWidth &&
                      label.scrollWidth <= label.clientWidth &&
                      (!value || value.scrollWidth <= value.clientWidth)};
                })""")
                assert len(rows) == 7, rows
                assert all(row['valid'] and row['inside'] and row['separated'] and row['noOverflow']
                           for row in rows), (width, rows)
                assert page.locator('#bizCaps').inner_text().count('Sin registros todavía') == 1
                assert page.locator('#feed li').evaluate(
                    "node => getComputedStyle(node).gridTemplateColumns.split(' ').length") == 3
        finally:
            browser.close()


if __name__ == '__main__':
    test_business_rows()
    print('Filas Business: 7 casos en 4 anchos; feed de actividad sin cambios.')
