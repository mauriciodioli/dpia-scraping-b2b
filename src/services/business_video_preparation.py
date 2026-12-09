"""Prepare the operation 36 request without persisting it or scheduling production."""
import json
import re
from uuid import NAMESPACE_URL, UUID, uuid5

from flask import current_app

from services.agent_activation import video_quote, video_resources
from services.agent_configuration import AgentConfigurationStore, bad
from services.bot421_video import generation_preferences
from services.publication_covers import language_code
from services.query_preparation import PreparationError
from services.video_task_preferences import VideoTaskPreferences

LANGUAGES = {
    'es': {'es', 'espanol', 'español', 'spanish'},
    'en': {'en', 'english', 'inglés'},
    'it': {'it', 'italian', 'italiano'},
}
GENDERS = {'male': 'male', 'man': 'male', 'female': 'female', 'woman': 'female'}
CONTEXT_FIELDS = ('title', 'description', 'identity', 'country', 'city', 'postal_code',
                  'scope', 'category', 'offers', 'currency')


def _resources_for_language(catalog, language):
    def group(rows, *, voice=False):
        result = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            resource_id = row.get('id')
            gender = GENDERS.get(str(row.get('gender') or '').strip().casefold())
            spoken = str(row.get('language') or '').strip().casefold().split('-')[0]
            if (not gender or not isinstance(resource_id, str) or resource_id == 'auto'
                    or not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', resource_id)
                    or (voice and spoken not in LANGUAGES[language])
                    or (not voice and spoken and spoken not in LANGUAGES[language])):
                continue
            result.setdefault(gender, []).append(resource_id)
        return result

    avatars = group(catalog['avatars'])
    voices = group(catalog['voices'], voice=True)
    pairs = [(min(avatars[gender]), min(voices[gender])) for gender in avatars.keys() & voices.keys()]
    if not pairs:
        bad('No hay un avatar y una voz del mismo género compatibles con el idioma del negocio.', 409)
    return min(pairs)


def business_video_request_id(owner, root, publication_id):
    return str(uuid5(NAMESPACE_URL, f'dpia:business-video:{owner}:{root}:{publication_id}'))


def prepare_business_video(owner, business):
    """Build the internal generate body from the authenticated owner's business projection."""
    if type(owner) is not int or owner < 1:
        bad('Sesión de usuario requerida.', 401)
    if not isinstance(business, dict):
        bad('El negocio no está disponible.', 404)
    schedule = business.get('schedule') or {}
    root = schedule.get('id')
    try:
        if str(UUID(root)) != root:
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        bad('El negocio no tiene una programación válida.', 422)

    operations = business.get('operations') or {}
    microsite, commercial = (operations.get(key) or {} for key in ('10', '34'))
    if any(entry.get('state') not in ('COMPLETED', 'DELIVERED') for entry in (microsite, commercial)):
        bad('El micrositio y el contenido comercial deben estar completados.', 409)
    publication = microsite.get('publication') or {}
    publication_id = publication.get('publication_id')
    if type(publication_id) is not int or publication_id < 1 or publication.get('microsite_id') != publication_id:
        bad('El micrositio no tiene una publicación válida.', 409)

    content = commercial.get('content') or {}
    script = content.get('video_script')
    if not isinstance(script, str) or not script.strip():
        bad('El contenido comercial no tiene un guion de video.', 409)
    raw_language = (content.get('language') or (microsite.get('confirmed_context') or {}).get('language'))
    tag = str(raw_language or '').strip().casefold().replace('_', '-')
    tag = tag.split('-', 1)[0].split(' (', 1)[0]
    language = language_code(tag) or next((code for code, names in LANGUAGES.items() if tag in names), None)
    if language not in LANGUAGES:
        supplied = str(raw_language or 'sin informar')[:100]
        error = PreparationError(
            f'Idioma del negocio no compatible con el video: {supplied}. Agents admite es, en e it.', 422)
        error.code = 'business_video_language_unsupported'
        raise error

    store = current_app.extensions.get('agent_configuration_store') or AgentConfigurationStore()
    # Existing owner/publication check and task lookup or preparation.
    task = store.prepare_publication_video(owner, publication_id)
    agent_id, task_id = task['agent_id'], task['id']
    preferences = VideoTaskPreferences().section(owner, agent_id, task_id, 'production')
    catalog = video_resources(owner, agent_id, task_id, language, preserve_error=True)
    if catalog.get('errors'):
        errors = [value for value in catalog['errors'] if isinstance(value, str)]
        if errors:
            error = PreparationError(', '.join(errors), 409)
            error.code = errors[0]
            raise error
    if catalog.get('ready') is not True:
        bad('El catálogo de video no está listo para el idioma del negocio.', 409)
    avatar_id, voice_id = _resources_for_language(catalog, language)
    context = {key: content[key] for key in CONTEXT_FIELDS if content.get(key) is not None}
    body = {
        'duration': 15, 'format': preferences['values']['format'], 'language': language,
        'avatar_id': avatar_id, 'voice_id': voice_id, 'background': {'type': 'auto'},
        'expected_revision': preferences['revision'], 'custom_script': script,
        'instructions': json.dumps(context, ensure_ascii=False, sort_keys=True),
        'idempotency_key': business_video_request_id(owner, root, publication_id),
    }
    configuration, _, _ = generation_preferences(body)
    quote = video_quote(owner, agent_id, task_id, configuration, preserve_error=True)
    # Operation 36 is the automatic business-cover workflow. Preserve the
    # existing task budget and all other production preferences.
    values = {**preferences['values'], 'duration_seconds': 15,
              'automatic_production': True, 'commercial_approval': True}
    if values != preferences['values']:
        preferences = VideoTaskPreferences().section(
            owner, agent_id, task_id, 'production',
            {'expected_revision': preferences['revision'], 'values': values})
        body['expected_revision'] = preferences['revision']
    return {
        'owner_id': owner, 'publication_id': publication_id, 'business_content_parent': root,
        'business_operation_id': 36, 'generation_body': body, 'indicative_quote': quote,
        'requires_commercial_authorization': True,
        'agent_id': agent_id, 'task_id': task_id,
    }
