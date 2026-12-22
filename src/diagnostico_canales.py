"""Comprueba los canales internos de la oficina sin mostrar secretos ni datos de negocio.

    docker exec ms202611sb2b python diagnostico_canales.py ID_USUARIO [PUBLICACION_ID]
"""
import sys

from flask import Flask


def probar(nombre, consulta):
    from services.business_client import BusinessError
    try:
        datos = consulta()
    except BusinessError as exc:
        print(f'{nombre}: FALLA · {exc.code} · {exc.detalle}')
        return None
    print(f'{nombre}: OK')
    return datos


def main(argumentos):
    if not argumentos or len(argumentos) > 2 or not all(a.isascii() and a.isdecimal() and int(a) > 0 for a in argumentos):
        print(__doc__)
        return 2
    import config
    from services import bot421_client, business_client
    app = Flask(__name__)
    app.config.from_object(config)
    owner = int(argumentos[0])
    with app.app_context():
        lista = probar('Business · negocios', lambda: business_client.listar_negocios(owner))
        if lista is not None:
            print('  negocios encontrados:', len(lista.get('negocios', [])))
        if len(argumentos) == 2:
            pid = int(argumentos[1])
            probar('Business · resumen', lambda: business_client.area(owner, pid, 'resumen'))
            probar('Bot421 · resumen', lambda: bot421_client.area(owner, pid, 'resumen'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
