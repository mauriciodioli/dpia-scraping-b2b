"""Transactional MySQL repository for the two manually provisioned PWA tables.

Separate metadata deliberately prevents db.create_all() from provisioning them.
"""
import hashlib
import json
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from uuid import NAMESPACE_URL, uuid5
from model.usuario import Usuario
from sqlalchemy import Table, Column, MetaData, Integer, String, Text, DateTime, JSON, select, func, update, case, cast, type_coerce
from sqlalchemy.dialects.mysql import CHAR, insert
from sqlalchemy.exc import IntegrityError
from services.query_preparation import PreparationError
from utils.db_session import get_db_session
from services.active_user import active_user
from contextlib import nullcontext

metadata = MetaData()
cupos = Table('pwa_scraping_cupos', metadata,
    Column('usuario_id', Integer, primary_key=True),
    Column('ejecuciones_habilitadas', Integer, nullable=False))
operaciones = Table('pwa_scraping_operaciones', metadata,
    Column('operacion_id', String(36), primary_key=True), Column('usuario_id', Integer),
    Column('solicitud_hash', String(64)), Column('origen', String(80)),
    Column('estado', String(20)), Column('contexto_json', Text), Column('resultado_json', Text),
    Column('proveedor_trabajo_id', String(160)), Column('creado_en', DateTime),
    Column('actualizado_en', DateTime))
HELD = ('reserved', 'dispatching', 'pending', 'consumed')
POINT_COST = case((operaciones.c.origen == 'promocion', 5), (operaciones.c.origen == 'recarga', 0), else_=1)

# Package totals are authoritative in cents. Per-point labels are informational.
TOPUP_PACKAGES = {
    499: ('base', 100, '0.0499'),
    1299: ('exploratore', 300, '0.0433'),
    2999: ('completo', 800, '0.03749'),
}
TOPUP_POLICY_REVISION = 1


def topup_package(amount_cents):
    if type(amount_cents) is not int or amount_cents not in TOPUP_PACKAGES:
        raise PreparationError('Elegí un paquete de recarga válido.', 400)
    package, points, rate = TOPUP_PACKAGES[amount_cents]
    return {'package': package, 'amount_cents': amount_cents, 'currency': 'USD',
            'points': points, 'usd_per_credit': rate, 'policy_revision': TOPUP_POLICY_REVISION}


def self_topup_allowed(user_id):
    user=active_user(user_id)
    return bool(user and privileged_credit_role(user.roll))

def privileged_credit_role(role):
    return str(role or '').strip().casefold() in {'administrador','admin','avanzado','advanced'}


def used_points(conn, user_id):
    return int(conn.execute(select(func.coalesce(func.sum(POINT_COST), 0)).where(
        operaciones.c.usuario_id == user_id, operaciones.c.estado.in_(HELD))).scalar_one())


TRANSITIONS = {'reserved': {'dispatching', 'released'},
               'dispatching': {'consumed', 'pending', 'released'},
               'pending': {'consumed', 'released'}}


def decode(value):
    return json.loads(value) if isinstance(value, str) else value


def fingerprint(prepared):
    payload = {**prepared, 'context': {k: v for k, v in prepared['context'].items() if k != 'fecha'}}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class MySQLScrapingQuota:
    def _engine(self):
        """Comprueba que el almacenamiento sea MySQL. No entrega el motor: las consultas van por el gestor."""
        with get_db_session() as session:
            if session.get_bind().dialect.name != 'mysql':
                raise PreparationError('El contador requiere MySQL.', 503)

    def _lock(self, conn, user_id):
        stmt = insert(cupos).values(usuario_id=user_id, ejecuciones_habilitadas=6)
        conn.execute(stmt.on_duplicate_key_update(usuario_id=stmt.inserted.usuario_id))
        return conn.execute(select(cupos.c.ejecuciones_habilitadas).where(
            cupos.c.usuario_id == user_id).with_for_update()).scalar_one()

    def reserve_direct(self, operation_id, user_id, prepared):
        digest = fingerprint(prepared)
        try:
            with get_db_session() as _tx:
                conn = _tx.connection()
                total = self._lock(conn, user_id)
                existing = conn.execute(select(operaciones).where(
                    operaciones.c.operacion_id == operation_id).with_for_update()).mappings().first()
                if existing:
                    if existing['usuario_id'] != user_id or existing['solicitud_hash'] != digest:
                        raise PreparationError('El identificador pertenece a otro pedido.', 409)
                    return
                used = used_points(conn, user_id)
                if used >= total:
                    raise PreparationError('No quedan puntos disponibles.', 402)
                conn.execute(operaciones.insert().values(operacion_id=operation_id, usuario_id=user_id,
                    solicitud_hash=digest, origen=prepared['sources'][0], estado='reserved',
                    contexto_json=json.dumps(prepared, ensure_ascii=False)))
        except IntegrityError:
            raise PreparationError('El identificador de operación ya está registrado.', 409) from None

    def operation(self, operation_id, user_id):
        with get_db_session() as _tx:
            conn = _tx.connection()
            row = conn.execute(select(operaciones).where(operaciones.c.operacion_id == operation_id,
                operaciones.c.usuario_id == user_id)).mappings().first()
            if not row or row['origen'] in ('promocion','recarga'):
                return None
            outcome = decode(row['resultado_json'])
            return {'operation_id': row['operacion_id'], 'source': row['origen'], 'state': row['estado'],
                    'outcome': json.dumps(outcome) if outcome is not None else None,
                    'prepared': decode(row['contexto_json'])}

    def transition(self, operation_id, user_id, state, payload=None):
        with get_db_session() as _tx:
            conn = _tx.connection()
            self._lock(conn, user_id)
            row = conn.execute(select(operaciones.c.estado).where(
                operaciones.c.operacion_id == operation_id, operaciones.c.usuario_id == user_id
            ).with_for_update()).first()
            if not row or state not in TRANSITIONS.get(row[0], set()):
                return False
            values = {'estado': state}
            if payload is not None:
                values['resultado_json'] = json.dumps(payload, ensure_ascii=False)
                values['proveedor_trabajo_id'] = payload.get('provider_job_id')
            conn.execute(update(operaciones).where(operaciones.c.operacion_id == operation_id,
                operaciones.c.usuario_id == user_id).values(**values))
            return True

    def credits(self, user_id, *, connection=None):
        with (nullcontext(connection) if connection is not None else get_db_session()) as resource:
            conn = resource if connection is not None else resource.connection()
            total = self._lock(conn, user_id)
            counts = dict(conn.execute(select(operaciones.c.estado, func.sum(POINT_COST)).where(
                operaciones.c.usuario_id == user_id).group_by(operaciones.c.estado)).all())
            ledger = operaciones.c
            meta = type_coerce(case((func.json_valid(ledger.contexto_json) == 1, ledger.contexto_json), else_='{}'), JSON)
            service_id = meta['service_operation'].as_string()
            video_id = meta['video_operation'].as_string()
            ledger_id = ledger.operacion_id
            if conn.dialect.name == 'mysql':
                # JSON strings and legacy ASCII ledger IDs need a common collation
                # before either COALESCE resolves its result type.
                identifier_type = CHAR(charset='utf8mb4')
                service_id, video_id, ledger_id = (
                    cast(identifier, identifier_type).collate('utf8mb4_bin')
                    for identifier in (service_id, video_id, ledger_id)
                )
            group = func.coalesce(service_id, video_id)
            key = func.coalesce(group, ledger_id)
            rows = conn.execute(select(
                key.label('id'), ledger.origen.label('source'), func.max(group).label('group_id'),
                func.max(ledger.estado).label('state'), func.min(ledger.contexto_json).label('context'),
                func.max(ledger.resultado_json).label('result'), func.min(ledger.creado_en).label('created'),
                func.sum(POINT_COST).label('points'),
                func.sum(case((ledger.estado.in_(('reserved', 'dispatching', 'pending')), POINT_COST), else_=0)).label('reserved'),
                func.sum(case((ledger.estado == 'consumed', POINT_COST), else_=0)).label('consumed'),
                func.sum(case((ledger.estado == 'released', POINT_COST), else_=0)).label('released'),
            ).where(ledger.usuario_id == user_id).group_by(key, ledger.origen)
                .order_by(func.min(ledger.creado_en).desc(), key).limit(30)).mappings()
            reserved = sum(int(counts.get(state, 0)) for state in ('reserved', 'dispatching', 'pending'))
            consumed = int(counts.get('consumed', 0))
            operations = []
            for row in rows:
                source, result = row['source'], row['result']
                movement = {'operation_id': row['id'], 'source': source, 'state': row['state'], 'cost': int(row['points'])}
                if row['group_id']:
                    info = decode(row['context']) or {}
                    commercial = info.get('commercial') or {}
                    receipt = decode(result) or {}
                    movement.update(grouped=True, reserved_points=int(row['reserved']),
                        consumed_points=int(row['consumed']), released_points=int(row['released']),
                        state='pending' if row['reserved'] else 'consumed' if row['consumed'] else 'released',
                        created_at=row['created'].isoformat() + 'Z' if row['created'] else None,
                        authorized_amount=commercial.get('amount'), job_id=info.get('job_id'),
                        result_id=receipt.get('result_id'), settled_amount=receipt.get('settled_amount'))
                if source == 'recarga':
                    credit = decode(result) or {}
                    movement['amount'] = credit.get('credited_points', 0)
                    if credit.get('currency') == 'USD' and type(credit.get('paid_cents')) is int:
                        movement['paid_cents'] = credit['paid_cents']
                operations.append(movement)
            return {'initial': total, 'available': max(0, total-reserved-consumed),
                    'reserved': reserved, 'consumed': consumed, 'operations': operations}

    def grant_points(self, user_id, amount, request_id, *, admin_only=False):
        """Role-authorized self-credit, atomic and idempotent; uses existing tables only."""
        if type(amount) is not int or amount != 6:
            raise PreparationError('La recarga autorizada es de 6 puntos.',400)
        digest=hashlib.sha256(json.dumps({'user_id':user_id,'amount':amount,'action':'self_credit'},sort_keys=True).encode()).hexdigest()
        with get_db_session() as _tx:
            conn = _tx.connection()
            user=conn.execute(select(Usuario.activo,Usuario.roll).where(Usuario.id==user_id).with_for_update()).first()
            if not user or not user.activo:
                raise PreparationError('Iniciá sesión.',401)
            if not privileged_credit_role(user.roll) or (admin_only and str(user.roll or '').strip().casefold() not in {'administrador','admin'}):
                raise PreparationError('Solo administradores y usuarios avanzados pueden cargar puntos sin pago.',403)
            return self._apply_credit(conn, user_id, amount, request_id, digest,
                                      {'action': 'self_credit', 'actor_user_id': user_id, 'amount': amount})

    def credit_verified_payment(self, user_id, payment):
        package = topup_package(payment['expected_cents'])
        if (payment['paid_cents'] != package['amount_cents']
                or any(payment[key] != package[key] for key in
                       ('points', 'currency', 'policy_revision', 'usd_per_credit'))):
            raise PreparationError('El pago no coincide con el paquete cotizado.', 409)
        reference = str(uuid5(NAMESPACE_URL, f"dpia:topup:{payment['provider']}:{payment['capture_id']}"))
        details = {**payment, 'action': 'paid_topup', 'package': package['package']}
        digest = hashlib.sha256(json.dumps({'user_id': user_id, **details}, sort_keys=True).encode()).hexdigest()
        with get_db_session() as _tx:
            conn = _tx.connection()
            user = conn.execute(select(Usuario.activo).where(Usuario.id == user_id)
                                .with_for_update()).scalar_one_or_none()
            if user is None:
                raise PreparationError('Titular inexistente.', 404)
            return self._apply_credit(conn, user_id, package['points'], reference, digest, details)

    def _lock_credit_agent(self, conn, user_id):
        # Match the engine lock order: legacy agent before shared quota.
        from services.agent_configuration import agentes
        return conn.execute(select(agentes).where(
            agentes.c.usuario_id == user_id).with_for_update()).mappings().first()

    def _sync_credit_budget(self, conn, agent, total, now):
        if not agent:
            return
        from services.agent_configuration import agentes
        config = dict(agent['configuracion'] or {})
        if config.get('_deleted_at'):
            return
        binding = (config.get('engine_binding') or {}).get('id')
        zone = agent['zona_horaria']
        day = now.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone)).date()
        if agent['periodo_presupuesto'] == 'SEMANA':
            start = day - timedelta(days=day.weekday())
            period = f'week:{start.isoformat()}:{zone}'
        elif agent['periodo_presupuesto'] == 'MES':
            period = f'month:{day.replace(day=1).isoformat()}:{zone}'
        else:
            raise PreparationError('Período de presupuesto inválido.', 409)
        rows = conn.execute(select(operaciones.c.origen, operaciones.c.contexto_json).where(
            operaciones.c.usuario_id == agent['usuario_id'],
            operaciones.c.estado.in_(HELD)).with_for_update()).all()
        used = committed = 0
        for source, raw in rows:
            cost = 0 if source == 'recarga' else 5 if source == 'promocion' else 1
            used += cost
            try:
                ctx = decode(raw)
            except (ValueError, TypeError):
                ctx = None
            if binding and isinstance(ctx, dict) and ctx.get('agent_id') == binding and ctx.get('period') == period:
                committed += cost
        budget = max(0, total - used) + committed
        if agent['presupuesto_puntos_periodo'] != budget or config.get('points') != budget:
            config['points'] = budget
            conn.execute(update(agentes).where(agentes.c.id == agent['id'],
                agentes.c.usuario_id == agent['usuario_id']).values(
                presupuesto_puntos_periodo=budget, configuracion=config,
                version_config=agent['version_config'] + 1, actualizado_en=now))

    def _apply_credit(self, conn, user_id, amount, request_id, digest, details):
        agent = self._lock_credit_agent(conn, user_id)
        total = self._lock(conn, user_id)
        previous = conn.execute(select(operaciones).where(operaciones.c.operacion_id == request_id)
                                .with_for_update()).mappings().first()
        if previous:
            if (previous['usuario_id'] != user_id or previous['origen'] != 'recarga'
                    or previous['solicitud_hash'] != digest):
                raise PreparationError('El identificador de recarga ya está utilizado.', 409)
            return {'credited_points': amount, 'reused': True}
        if total > 2147483647 - amount:
            raise PreparationError('La cantidad supera el límite del saldo.', 400)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        conn.execute(update(cupos).where(cupos.c.usuario_id == user_id)
                     .values(ejecuciones_habilitadas=total + amount))
        self._sync_credit_budget(conn, agent, total + amount, now)
        # A credit movement has no hold or debit.
        result = {'credited_points': amount}
        if details['action'] == 'paid_topup':
            result.update(paid_cents=details['paid_cents'], currency=details['currency'])
        conn.execute(operaciones.insert().values(
            operacion_id=request_id, usuario_id=user_id, origen='recarga', estado='released',
            solicitud_hash=digest, contexto_json=json.dumps(details),
            resultado_json=json.dumps(result), creado_en=now, actualizado_en=now))
        return {'credited_points': amount, 'reused': False}

    def grant_test(self, user_id):
        with get_db_session() as _tx:
            conn = _tx.connection()
            self._lock(conn, user_id)
            conn.execute(update(cupos).where(cupos.c.usuario_id == user_id).values(
                ejecuciones_habilitadas=cupos.c.ejecuciones_habilitadas+6))

    def history(self, user_id, offset=0):
        with get_db_session() as _tx:
            conn = _tx.connection()
            # Sort only lightweight IDs. Large JSON results can exhaust MySQL's
            # sort buffer when included in the ordered SELECT (error 1038).
            # Legacy text rows may contain empty/non-JSON payloads. Never let
            # one such row break the entire history listing.
            context_json=case((func.json_valid(operaciones.c.contexto_json)==1,operaciones.c.contexto_json),else_='{}')
            result_json=case((func.json_valid(operaciones.c.resultado_json)==1,operaciones.c.resultado_json),else_='{}')
            ids = conn.execute(select(operaciones.c.operacion_id).where(
                operaciones.c.usuario_id == user_id, ~operaciones.c.origen.in_(('promocion','recarga')))
                .order_by(operaciones.c.creado_en.desc(), operaciones.c.operacion_id)
                .offset(offset).limit(25)).scalars().all()
            def summary_text(path):
                value = func.json_extract(context_json, path)
                if conn.dialect.name == 'mysql':
                    value = func.json_unquote(value)
                return value
            product_count = (func.json_length(result_json, '$.products')
                             if conn.dialect.name == 'mysql' else
                             func.json_array_length(result_json, '$.products'))
            rows_by_id = {}
            if ids:
                # Return scalar summaries only; never transfer/decode saved media or results.
                rows_by_id = {row['operacion_id']: row for row in conn.execute(select(
                    operaciones.c.operacion_id, operaciones.c.origen, operaciones.c.estado,
                    operaciones.c.creado_en,
                    func.substr(summary_text('$.user_message'), 1, 500).label('query'),
                    summary_text('$.context.ciudad').label('city'),
                    summary_text('$.context.categoria').label('category'),
                    func.coalesce(product_count, 0).label('product_count')
                ).where(operaciones.c.usuario_id == user_id,
                        operaciones.c.operacion_id.in_(ids[:24]),
                        func.json_extract(context_json, '$.agent_id').is_(None))).mappings()}
            history = []
            for key in ids[:24]:
                row = rows_by_id.get(key)
                if row is None:
                    continue
                history.append({'operation_id': row['operacion_id'], 'source': row['origen'],
                    'state': row['estado'], 'query': row['query'] or '',
                    'city': row['city'] or '', 'category': row['category'] or '',
                    'created_at': row['creado_en'].isoformat() if row['creado_en'] else None,
                    'product_count': row['product_count']})
            return {'operations': history, 'has_more': len(ids)>24, 'next_offset': offset+min(24,len(ids))}

    def image_stage(self, operation_id, user_id, index, *, token=None, stage=None):
        """Claim once or save a gallery without changing the scraping allowance."""
        import uuid
        with get_db_session() as _tx:
            conn = _tx.connection()
            self._lock(conn, user_id)
            row = conn.execute(select(operaciones).where(operaciones.c.operacion_id == operation_id,
                operaciones.c.usuario_id == user_id).with_for_update()).mappings().first()
            if not row:
                raise PreparationError('Operación no encontrada.', 404)
            if row['estado'] != 'consumed':
                raise PreparationError('El scraping todavía no tiene resultados confirmados.', 409)
            outcome = decode(row['resultado_json']) or {}
            if not 0 <= index < len(outcome.get('products') or []):
                raise PreparationError('Producto no encontrado.', 404)
            stages = outcome.setdefault('image_stages', {})
            previous = stages.get(str(index), {})
            if token is None:
                if previous.get('status') == 'complete':
                    return previous
                if previous.get('status') in ('loading', 'pending'):
                    raise PreparationError('Las imágenes están pendientes de confirmación. No se reenviará la solicitud.', 409)
                previous = {'status': 'loading', 'token': str(uuid.uuid4())}
                stages[str(index)] = previous
            else:
                if previous.get('token') != token:
                    raise PreparationError('La preparación de imágenes cambió.', 409)
                stages[str(index)] = stage
            conn.execute(update(operaciones).where(operaciones.c.operacion_id == operation_id,
                operaciones.c.usuario_id == user_id).values(resultado_json=json.dumps(outcome, ensure_ascii=False)))
            return stages[str(index)]

    def image_tasks(self, user_id=None):
        """Discover durable image jobs in existing JSON, including after a restart."""
        with get_db_session() as _tx:
            conn = _tx.connection()
            query=select(operaciones).where(operaciones.c.origen=='amazon',
                operaciones.c.estado=='consumed',
                operaciones.c.resultado_json.like('%"queue_kind": "base44_images"%'))
            if user_id is not None:query=query.where(operaciones.c.usuario_id==user_id)
            rows=conn.execute(query).mappings().all()
            tasks=[]
            for row in rows:
                outcome=decode(row['resultado_json']) or {}
                for index,stage in outcome.get('image_stages',{}).items():
                    if stage.get('queue_kind')!='base44_images':continue
                    products=outcome.get('products') or []
                    if not str(index).isdigit() or int(index)>=len(products):continue
                    tasks.append(dict(operation_id=row['operacion_id'],user_id=row['usuario_id'],
                                      product_index=int(index),product=products[int(index)],stage=stage))
            return tasks

    def image_task(self, operation_id, user_id, index, *, initial=None, replace_legacy=None, claim=False, retry=False, token=None, changes=None, now=None):
        """Atomic queue/lease/CAS inside resultado_json; never changes point charges."""
        import time
        import uuid
        now=time.time() if now is None else now
        with get_db_session() as _tx:
            conn = _tx.connection()
            self._lock(conn,user_id)
            row=conn.execute(select(operaciones).where(operaciones.c.operacion_id==operation_id,
                operaciones.c.usuario_id==user_id).with_for_update()).mappings().first()
            if not row:raise PreparationError('Operación no encontrada.',404)
            if row['origen']!='amazon' or row['estado']!='consumed':
                raise PreparationError('Se requiere una búsqueda Amazon confirmada.',409)
            outcome=decode(row['resultado_json']) or {}
            if type(index) is not int or not 0<=index<len(outcome.get('products') or []):
                raise PreparationError('Producto no encontrado.',404)
            stages=outcome.setdefault('image_stages',{});old=stages.get(str(index))
            if initial is not None:
                if old and not (replace_legacy is not None and old==replace_legacy and
                    old.get('queue_kind')!='base44_images' and old.get('status')!='complete'):
                    return old
                stage={**initial,'queue_kind':'base44_images','status':'pending',
                    'idempotency_key':'pwa-images:'+str(uuid.uuid4()),
                    'created_at':now,'updated_at':now,'next_check_at':0,'lease_until':0}
            elif retry:
                if not old or old.get('queue_kind')!='base44_images':return old
                if old.get('status')=='complete' or old.get('lease_until',0)>now:return old
                stage={**old,'retry_requested':True,'status':'pending','next_check_at':0,'updated_at':now}
            elif claim:
                if (not old or old.get('queue_kind')!='base44_images' or
                    old.get('status') not in ('pending','running') or
                    old.get('lease_until',0)>now or old.get('next_check_at',0)>now):return None
                stage={**old,'lease_token':str(uuid.uuid4()),'lease_until':now+240,'updated_at':now}
            elif changes is not None:
                if not old or old.get('lease_token')!=token:return None
                stage={**old,**changes,'updated_at':now}
            else:return old
            stages[str(index)]=stage
            conn.execute(update(operaciones).where(operaciones.c.operacion_id==operation_id,
                operaciones.c.usuario_id==user_id).values(resultado_json=json.dumps(outcome,ensure_ascii=False)))
            return stage

    def novel_generation(self, operation_id, user_id, *, token=None, result=None, error=None, usage=None):
        """Durable OpenAI claim/result inside the existing reservation, without DDL."""
        import uuid
        with get_db_session() as _tx:
            conn = _tx.connection()
            self._lock(conn,user_id)
            row=conn.execute(select(operaciones).where(operaciones.c.operacion_id==operation_id,
                operaciones.c.usuario_id==user_id).with_for_update()).mappings().first()
            if not row:raise PreparationError('Operación no encontrada.',404)
            outcome=decode(row['resultado_json']) or {}
            generation=outcome.get('generation',{})
            claiming=token is None
            if claiming:
                if outcome.get('generation_result'):
                    return {'result':outcome['generation_result']}
                if row['estado']!='reserved' or generation.get('status')=='running':
                    raise PreparationError('La consulta de novedades ya está en preparación. Consultá su estado.',409)
                token=str(uuid.uuid4())
                outcome={'status':'pending','products':[],'generation':{'status':'running','token':token}}
                state='reserved'
            else:
                if row['estado']!='reserved' or generation.get('token')!=token or generation.get('status')!='running':
                    raise PreparationError('La preparación ya fue procesada.',409)
                if error:
                    outcome={'status':'failed','error':error,'products':[],'generation':{'status':'failed'}}
                    state='released'
                else:
                    clarification=result['needs_clarification']
                    outcome={'status':'clarification_required' if clarification else 'pending','products':[],
                             'generation':{'status':'complete'},'generation_result':result}
                    state='released' if clarification else 'reserved'
                if usage is not None:outcome['generation_usage']=usage
            conn.execute(update(operaciones).where(operaciones.c.operacion_id==operation_id,
                operaciones.c.usuario_id==user_id).values(estado=state,resultado_json=json.dumps(outcome,ensure_ascii=False)))
            return {'token':token} if claiming else {'result':result}
