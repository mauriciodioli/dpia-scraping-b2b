"""Authenticated ingestion into the existing DPIA public media bucket."""
import hashlib
import re
from uuid import UUID

from flask import current_app, jsonify

from model.usuario import Usuario

PNG = b'\x89PNG\r\n\x1a\n'
BUCKET = 'bucket_202404'
MAX_IMAGE_BYTES = 8 * 1024 * 1024


def ingest(raw, *, video=False):
    extension, content_type = ('mp4', 'video/mp4') if video else ('png', 'image/png')
    # The internal commercial endpoint authenticates the complete body before
    # dispatching here. Keep the owner/task binding inside that signed body.
    try:
        envelope, data = raw.split(b'\n', 1)
        import json
        meta = json.loads(envelope)
        if set(meta) != {'owner_id', 'task_id', 'sha256'}:
            raise ValueError
        owner, task, digest = (meta[key] for key in ('owner_id', 'task_id', 'sha256'))
        valid_media = (len(data) >= 16 and data[4:8] == b'ftyp') if video else data.startswith(PNG)
        if (type(owner) is not int or owner < 1 or str(UUID(task)) != task
                or not re.fullmatch(r'[0-9a-f]{64}', digest) or (not video and len(data) > MAX_IMAGE_BYTES)
                or not valid_media or hashlib.sha256(data).hexdigest() != digest):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        return jsonify(error='invalid_business_video' if video else 'invalid_business_image'), 400
    if not Usuario.query.filter_by(id=owner, activo=True).first():
        return jsonify(error='business_owner_unavailable'), 403
    if str(current_app.config.get('DPIA_BUSINESS_MEDIA_ENABLED', '')).lower() != 'true':
        return jsonify(error='business_media_unavailable'), 503
    from google.api_core.exceptions import PreconditionFailed, GoogleAPIError
    from google.cloud import storage
    from google.auth.exceptions import GoogleAuthError
    name = f'business/{owner}/{task}-{digest}.{extension}'
    try:
        blob = storage.Client().bucket(BUCKET).blob(name)
        try:
            blob.upload_from_string(data, content_type=content_type, if_generation_match=0, timeout=30)
        except PreconditionFailed:
            pass  # Same task and bytes produced the same immutable name.
    except (GoogleAPIError, GoogleAuthError, OSError):
        return jsonify(error='business_media_unavailable'), 503
    result = {'url': f'https://storage.googleapis.com/{BUCKET}/{name}', 'sha256': digest}
    if not video:
        result['illustrative'] = True
    return jsonify(result)
