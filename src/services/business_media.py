"""Authenticated ingestion into the existing DPIA public media bucket."""
import hashlib
from pathlib import Path
import re
from uuid import UUID

from flask import current_app, jsonify, request

from model.usuario import Usuario

PNG = b'\x89PNG\r\n\x1a\n'
BUCKET = 'bucket_202404'


def ingest(raw):
    # The internal commercial endpoint authenticates the complete body before
    # dispatching here. Keep the owner/task binding inside that signed body.
    try:
        envelope, image = raw.split(b'\n', 1)
        import json
        meta = json.loads(envelope)
        if set(meta) != {'owner_id', 'task_id', 'sha256'}:
            raise ValueError
        owner, task, digest = (meta[key] for key in ('owner_id', 'task_id', 'sha256'))
        if (type(owner) is not int or owner < 1 or str(UUID(task)) != task
                or not re.fullmatch(r'[0-9a-f]{64}', digest) or len(image) > 8 * 1024 * 1024
                or not image.startswith(PNG) or hashlib.sha256(image).hexdigest() != digest):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        return jsonify(error='invalid_business_image'), 400
    if not Usuario.query.with_entities(Usuario.id).filter_by(id=owner, activo=True).first():
        return jsonify(error='business_owner_unavailable'), 403
    if str(current_app.config.get('DPIA_BUSINESS_MEDIA_ENABLED', '')).lower() != 'true':
        return jsonify(error='business_media_disabled'), 503
    from google.api_core.exceptions import PreconditionFailed, GoogleAPIError
    from google.cloud import storage
    from google.auth.exceptions import DefaultCredentialsError, GoogleAuthError
    name = f'business/{owner}/{task}-{digest}.png'
    try:
        try:
            client = storage.Client()
        except DefaultCredentialsError:
            credentials = Path(current_app.root_path) / 'utils' / 'upload_to_gcs.json'
            if not credentials.is_file():
                raise
            client = storage.Client.from_service_account_json(str(credentials))
        blob = client.bucket(BUCKET).blob(name)
        try:
            blob.upload_from_string(image, content_type='image/png', if_generation_match=0, timeout=30)
        except PreconditionFailed:
            pass  # Same task and bytes produced the same immutable name.
    except (GoogleAPIError, GoogleAuthError, OSError, ValueError) as error:
        current_app.logger.warning('Business media upload failed (%s)', type(error).__name__)
        return jsonify(error='business_media_storage_failed'), 503
    return jsonify(url=f'https://storage.googleapis.com/{BUCKET}/{name}', sha256=digest, illustrative=True)
