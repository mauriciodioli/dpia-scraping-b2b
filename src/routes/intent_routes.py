"""Deterministic-first intent resolution; model fallback after three vague replies."""
from flask import Blueprint, current_app, jsonify, request, session
from services.intent_resolver import resolve, business_intention
from services.intent_openai import interpret, IntentProviderError

intent_bp = Blueprint('intent_resolver', __name__, url_prefix='/api/consultas')

@intent_bp.post('/resolver-intencion')
def resolve_intention():
    try:
        payload = request.get_json(silent=True)
        business = business_intention(payload)
        if business is not None:
            return jsonify(success=True, **business)
        result = resolve(payload)
        # Confirmation of a previously interpreted objective must not call the model again.
        proposed = payload.get('proposed_objective') if isinstance(payload, dict) else None
        if payload.get('confirmed') is True and isinstance(proposed, str) and proposed.strip() and len(proposed) <= 2000:
            result['objective'] = proposed.strip()
            result['state'] = 'CONFIRMED'
            result['execution_allowed'] = True
            result['needs_ai_interpretation'] = False
            result['question'] = None
            result['confirmation'] = None
            return jsonify(success=True, **result)
        if not result['needs_ai_interpretation']:
            return jsonify(success=True, **result)

        # OpenAI is only a fallback for a third consecutive unresolved answer.
        # Never let a provider outage erase the conversation or block the chat.
        try:
            interpretation = interpret(payload, current_app.config)
        except (IntentProviderError, ValueError) as exc:
            current_app.logger.warning('Intent interpretation fallback unavailable: %s', type(exc).__name__)
            result['question'] = 'Todavía no pude precisar qué querés buscar. ¿Podés describir un ejemplo concreto?'
            result['needs_ai_interpretation'] = False
            result['ai_fallback_unavailable'] = True
            return jsonify(success=True, **result)

        if interpretation['sufficient'] and interpretation['objective'].strip():
            result['state'] = 'READY_TO_CONFIRM'
            result['objective'] = interpretation['objective']
            result['question'] = None
            result['confirmation'] = interpretation['objective'] + ' ¿La tarea está lista o querés agregar algo más?'
            result['task_preview'].update({
                'task_title': interpretation['task_title'],
                'search_type': interpretation['search_type'],
                'search_market': interpretation['search_market'],
                'product_category': interpretation['product_category'],
                'budget': interpretation['budget'],
                'expected_result': interpretation['expected_result'],
                'missing_required': []
            })
        else:
            result['question'] = interpretation['question'].strip() or result['question']
            result['task_preview']['missing_required'] = interpretation['missing_required']
        result['needs_ai_interpretation'] = False
        result['ai_fallback_used'] = True
        result['execution_allowed'] = False
        return jsonify(success=True, **result)
    except ValueError as exc:
        return jsonify(success=False, error=str(exc)), 400

@intent_bp.get('/negocio/ubicaciones')
def business_locations():
    from services.business_publication import publication_locations
    from services.query_preparation import PreparationError

    if type(session.get('user_id')) is not int:
        return jsonify(error='session_required'), 401
    country = request.args.get('country')
    if country is not None and not 1 <= len(country.strip()) <= 100:
        return jsonify(error='invalid_payload'), 400
    try:
        response = jsonify(locations=publication_locations(country))
        response.headers['Cache-Control'] = 'private, no-store'
        return response
    except PreparationError as error:
        return jsonify(error=str(error)), error.status


@intent_bp.get('/negocio/catalogo-micrositio')
def business_publication_catalog():
    from services.business_publication import publication_catalog
    from services.query_preparation import PreparationError

    if type(session.get('user_id')) is not int or session['user_id'] < 1:
        return jsonify(error='session_required'), 401
    args = request.args
    scope_id = args.get('ambito_id', type=int)
    if 'ambito_id' in args and scope_id is None:
        return jsonify(error='invalid_business_publication'), 400
    try:
        rows = publication_catalog(args.get('codigo_postal_id', type=int), args.get('idioma'), scope_id)
    except PreparationError as error:
        return jsonify(error=str(error)), error.status
    return jsonify(items=rows), 200, {'Cache-Control': 'private, no-store'}


@intent_bp.route('/negocio/progreso', methods=['GET', 'POST'])
def business_progress():
    from urllib.parse import urlsplit
    from uuid import UUID
    from services.business_progress import relay_business
    from services.query_preparation import PreparationError

    owner = session.get('user_id')
    if type(owner) is not int or owner < 1:
        return jsonify(error='session_required'), 401
    objective = schedule_id = None
    resume = False
    operation_id = None
    publication_context = None
    authorization = None
    if request.method == 'GET' and 'schedule_id' in request.args:
        schedule_id = request.args['schedule_id']
        try:
            if str(UUID(schedule_id)) != schedule_id:
                raise ValueError()
        except ValueError:
            return jsonify(error='invalid_schedule'), 400
    if request.method == 'POST':
        origin = request.headers.get('Origin')
        try:
            same_origin = not origin or urlsplit(origin).netloc == request.host
        except ValueError:
            same_origin = False
        action = request.headers.get('X-DPIA-Action')
        if (action not in ('start-business', 'continue-business', 'continue-operation', 'authorize-operation')
                or request.headers.get('Sec-Fetch-Site') == 'cross-site'
                or not same_origin):
            return jsonify(error='invalid_origin'), 403
        if not request.is_json or not 0 < (request.content_length or 0) <= 20000:
            return jsonify(error='invalid_payload'), 400
        payload = request.get_json(silent=True)
        resume = action in ('continue-business', 'continue-operation')
        if action == 'authorize-operation':
            # Owner authorizes one recurring operation: exact fields only, the timetable is built by Agents.
            fields = {'schedule_id', 'operation_id', 'authorization_id', 'expected_revision'}
            if not isinstance(payload, dict) or set(payload) != fields:
                return jsonify(error='invalid_payload'), 400
            if payload['operation_id'] != 30 or type(payload['expected_revision']) is not int or payload['expected_revision'] < 1:
                return jsonify(error='invalid_operation'), 400
            try:
                for key in ('schedule_id', 'authorization_id'):
                    if str(UUID(payload[key])) != payload[key]:
                        raise ValueError()
            except (TypeError, ValueError, AttributeError):
                return jsonify(error='invalid_payload'), 400
            authorization = {key: payload[key] for key in fields}
            schedule_id = payload['schedule_id']
        elif resume:
            fields = {'schedule_id', 'operation_id'} if action == 'continue-operation' else {'schedule_id'}
            if isinstance(payload, dict) and action == 'continue-operation' and 'publication_context' in payload:
                if payload.get('operation_id') != 10 or not isinstance(payload['publication_context'], dict):
                    return jsonify(error='invalid_payload'), 400
                fields.add('publication_context')
                publication_context = payload['publication_context']
            if not isinstance(payload, dict) or set(payload) != fields:
                return jsonify(error='invalid_payload'), 400
            schedule_id = payload['schedule_id']
            if action == 'continue-operation':
                operation_id = payload['operation_id']
                if type(operation_id) is not int or not 1 <= operation_id <= 36:
                    return jsonify(error='invalid_operation'), 400
            try:
                if str(UUID(schedule_id)) != schedule_id:
                    raise ValueError()
            except (TypeError, ValueError, AttributeError):
                return jsonify(error='invalid_schedule'), 400
        else:
            objective = payload.get('objective') if isinstance(payload, dict) and set(payload) == {'objective'} else None
            if not isinstance(objective, str) or not 1 <= len(objective.strip()) <= 4000:
                return jsonify(error='invalid_objective'), 400
    try:
        if publication_context is not None:
            from services.business_publication import confirm_publication

            plan = relay_business(owner, schedule_id=schedule_id)
            operation = (plan or {}).get('operations', {}).get('10', {})
            if not plan:
                return jsonify(error='schedule_not_found'), 404
            if operation.get('can_continue'):
                publication_context = confirm_publication(publication_context, owner)
            else:
                publication_context = None
        video_request = resume and operation_id == 36
        if authorization is not None:
            business = relay_business(owner, schedule_id=schedule_id, authorization=authorization)
            if not business:
                return jsonify(error='schedule_not_found'), 404
        elif video_request:
            business = relay_business(owner, schedule_id=schedule_id)
            if not business:
                return jsonify(error='schedule_not_found'), 404
        else:
            business = relay_business(owner, objective, schedule_id, resume=resume,
                operation_id=operation_id, publication_context=publication_context)
        if business and (request.method == 'GET' or video_request):
            from services.business_video_operation import project_business_video
            project_business_video(owner, business, start=video_request)
            if video_request:
                video = business['operations']['36']
                if video.get('http_status'):
                    return jsonify(error=video['error'], message=video['diagnostic'], business=business), video['http_status']
        response = jsonify(business=business)
        response.headers['Cache-Control'] = 'private, no-store'
        return response
    except PreparationError as error:
        return jsonify(error=str(error)), error.status
