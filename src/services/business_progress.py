"""Relay the owner's objective to Agents using the existing signed PWA channel."""
import hashlib
import hmac
import json
import time
from urllib.parse import urlsplit

import requests
from flask import current_app
from services.agent_activation import PATH
from services.query_preparation import PreparationError


def relay_business(owner, objective=None, schedule_id=None, *, resume=False, operation_id=None, publication_context=None,
                   authorization=None):
    base = current_app.config.get('AGENTS_INTERNAL_URL', '').rstrip('/')
    secret = current_app.config.get('PWA_ACTIVATION_SECRET', '')
    location = urlsplit(base)
    if (not secret or location.scheme not in ('http', 'https') or not location.hostname
            or location.username or location.password or location.path or location.query or location.fragment):
        raise PreparationError('business_integration_not_configured', 503)
    operation = ('authorize_business_operation' if authorization is not None else
                 'continue_business' if resume else 'start_business' if objective is not None else 'business_progress')
    payload = {'operation': operation, 'owner_id': owner}
    if objective is not None:
        payload['objective'] = objective
    elif schedule_id is not None:
        payload['schedule_id'] = schedule_id
    if operation_id is not None:
        payload['operation_id'] = operation_id
    if publication_context is not None:
        payload['publication_context'] = publication_context
    if authorization is not None:
        payload.update(authorization)
    raw = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    stamp = str(int(time.time()))
    signature = hmac.new(secret.encode(), stamp.encode() + b'\n' + PATH.encode() + b'\n' + raw,
                         hashlib.sha256).hexdigest()
    try:
        response = requests.post(base + PATH, data=raw, headers={'Content-Type': 'application/json',
            'X-DPIA-Timestamp': stamp, 'X-DPIA-Signature': signature},
            timeout=(3.05, 12), allow_redirects=False)
        try:
            data = response.json()
        except ValueError:
            data = None
        if response.status_code in (400, 404, 409) and isinstance(data, dict):
            error = data.get('error')
            code = error.get('code') if isinstance(error, dict) else error
            if operation_id == 13 and response.status_code == 409 and code in (
                    'business_operation_continuation_unavailable', 'business_relationships_catalog_unverified',
                    'business_relationships_mcp_required', 'business_relationships_mcp_target_changed'):
                raise PreparationError(code, 409)
            if operation_id is not None and code in ('invalid_contract', 'invalid_request', 'unknown_operation'):
                raise PreparationError('business_operation_continuation_unavailable', 409)
            if code in ('business_agent_required', 'business_budget_insufficient', 'agent_paused',
                        'business_dependencies_pending', 'business_codex_unavailable',
                        'business_publication_context_missing', 'business_operation_not_ready', 'business_operation_already_active', 'schedule_not_found',
                        'revision_conflict', 'idempotency_conflict'):
                raise PreparationError(code, response.status_code)
        if response.status_code != 200 and isinstance(data, dict):
            # Show the real code Agents returned instead of a generic message.
            error = data.get('error')
            code = error.get('code') if isinstance(error, dict) else error
            if isinstance(code, str) and code:
                raise PreparationError(code, response.status_code)
        if response.status_code != 200 or not isinstance(data, dict) or data.get('owner_id') != owner:
            raise PreparationError('business_agents_bad_response', response.status_code)
        business = data['business']
        if business is not None and not isinstance(business, dict):
            raise ValueError()
        return business
    except PreparationError:
        raise
    except requests.RequestException as error:
        raise PreparationError('business_agents_unreachable', 503) from error
    except (ValueError, KeyError) as error:
        raise PreparationError('business_agents_bad_response', 502) from error
