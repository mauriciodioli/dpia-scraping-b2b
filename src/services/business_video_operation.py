"""Operation 36 over the existing publication video and business progress services."""
from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

from services import bot421_video
from services.agent_history import read_agent_history
from services.business_video_preparation import business_video_request_id, prepare_business_video
from services.query_preparation import PreparationError


def project_business_video(owner, business, *, start=False):
    operations = business.setdefault('operations', {})
    dependencies = [10, 34]
    entry = {'dependencies': dependencies, 'debug': current_app.debug}
    operations['36'] = entry
    waiting = [key for key in dependencies
               if (operations.get(str(key)) or {}).get('state') not in ('COMPLETED', 'DELIVERED')]
    entry['waiting_for'] = waiting
    if waiting:
        entry['state'] = 'WAITING_DEPENDENCY'
        if start:
            entry.update(error='business_dependencies_pending', diagnostic='Faltan las operaciones 10 o 34.', http_status=409)
        return
    publication = operations['10'].get('publication') or {}
    publication_id = publication.get('publication_id')
    if type(publication_id) is not int or publication_id < 1:
        entry.update(state='PENDING', error='business_video_publication_missing',
                     diagnostic='La operación 10 no devolvió una publicación válida.', http_status=409)
        return
    root = business['schedule']['id']
    request_id = business_video_request_id(owner, root, publication_id)
    try:
        status = bot421_video.generation_status(owner, publication_id, request_id=request_id)
        state = status['state']
        if state == 'IDLE':
            entry.update(state='PENDING', can_continue=True, can_start_automatically=True)
        elif state == 'UNCONFIRMED':
            entry.update(state='UNCONFIRMED', can_retry=True, error='business_video_schedule_unconfirmed',
                         schedule_id=status['schedule_id'])
        else:
            entry.update(state=state, schedule_id=status['schedule_id'], job_id=status.get('job_id'),
                         error=status.get('reason_code'))
            tasks = status.get('tasks') or []
            if tasks:
                business['tasks'] = [task for task in business.get('tasks', []) if task.get('operation_id') != 36] + tasks
                if not entry.get('error'):
                    entry['error'] = next((task['error'] for task in reversed(tasks) if task.get('error')), None)
            if status.get('video_url'):
                entry['text'] = status['video_url']
            if status.get('job_id') and state in ('FAILED', 'COMPLETED', 'DELIVERED', 'REVIEWING'):
                try:
                    history = read_agent_history(owner, job_id=status['job_id'])
                except PreparationError as error:
                    entry['diagnostic'] = str(error)
                else:
                    entry['assessment'] = {key: history[key] for key in (
                        'manager_decision', 'result_classification', 'classification_reason',
                        'review_status', 'review_required', 'review_reason') if key in history}
                    entry['result_id'] = history.get('result_id')
                    if state == 'FAILED' and entry.get('error') and history.get('classification_reason'):
                        entry['diagnostic'] = history['classification_reason']
                    video = (history.get('result') or {}).get('video') or {}
                    if video.get('url'):
                        entry['text'] = video['url']
        if start and (entry.get('can_continue') or entry.get('can_retry')):
            prepared = prepare_business_video(owner, business)
            outcome = bot421_video.dispatch('generate', owner, publication_id, prepared['generation_body'], business=True)
            if isinstance(outcome, tuple):
                error, http_status = outcome
                entry.update(error=error['error'], diagnostic=error['message'], http_status=http_status,
                             can_start_automatically=False)
            else:
                entry.update(state=outcome['state'], schedule_id=outcome['schedule']['id'], error=None,
                             can_continue=False, can_retry=False, can_start_automatically=False)
    except PreparationError as error:
        entry.update(state=entry.get('state', 'PENDING'), error=getattr(error, 'code', 'business_video_preparation_failed'),
                     diagnostic=str(error), http_status=error.status, can_start_automatically=False)
    except SQLAlchemyError:
        current_app.logger.exception('Could not read or update business video status')
        entry.update(state=entry.get('state', 'PENDING'), error='business_video_storage_unavailable',
                     diagnostic='No se pudo consultar o guardar el estado del video.',
                     http_status=503, can_start_automatically=False)
