"""Signed ONLYOFFICE editor configuration and bounded document exchange."""
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import aiohttp
import jwt
from fastapi import HTTPException

from app.office import MAX_OFFICE_BYTES, office_kind


def enabled(settings):
    return bool(getattr(settings, 'onlyoffice_public_url', None) and
                getattr(settings, 'onlyoffice_jwt_secret', None) and
                settings.onlyoffice_jwt_secret.get_secret_value())


def exchange_token(settings, obj, key, purpose, hours=4):
    return jwt.encode({
        'sub': str(obj.id), 'owner': str(obj.owner_id), 'sha': obj.sha256,
        'key': key, 'scope': purpose,
        'exp': datetime.now(timezone.utc) + timedelta(hours=hours),
    }, settings.jwt_secret_key.get_secret_value(), algorithm='HS256')


def verify_exchange(settings, token, obj, purpose):
    try:
        payload = jwt.decode(token, settings.jwt_secret_key.get_secret_value(), algorithms=['HS256'],
                             options={'require': ['sub', 'owner', 'sha', 'key', 'scope', 'exp']})
        if (payload['sub'] != str(obj.id) or payload['owner'] != str(obj.owner_id) or
                payload['sha'] != obj.sha256 or payload['scope'] != purpose):
            raise ValueError('Document changed')
        return payload
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(403, 'Invalid Office exchange token') from exc


def editor_configuration(settings, obj, user):
    if not enabled(settings):
        return None
    if obj.size > MAX_OFFICE_BYTES:
        raise HTTPException(413, 'Office editor supports files up to 20 MB')
    kind = office_kind(obj.filename)
    if not kind:
        raise HTTPException(415, 'Unsupported Office file')
    key = uuid4().hex
    base = settings.onlyoffice_app_url.rstrip('/')
    document_url = f'{base}/api/v1/office/transfer/{obj.id}?token={exchange_token(settings, obj, key, "read")}'
    callback_url = f'{base}/api/v1/office/callback/{obj.id}?token={exchange_token(settings, obj, key, "save", 24)}'
    config = {
        'documentType': {'word': 'word', 'sheet': 'cell', 'slides': 'slide'}[kind],
        'document': {
            'fileType': obj.filename.rsplit('.', 1)[-1].lower(), 'key': key,
            'title': obj.filename, 'url': document_url,
            'permissions': {'edit': True, 'download': True, 'print': True, 'copy': True},
        },
        'editorConfig': {
            'callbackUrl': callback_url, 'mode': 'edit', 'lang': 'fa',
            'user': {'id': str(user.id), 'name': user.username},
            'customization': {'compactHeader': True, 'compactToolbar': True, 'autosave': True},
        },
        'type': 'desktop',
    }
    config['token'] = jwt.encode(config, settings.onlyoffice_jwt_secret.get_secret_value(), algorithm='HS256')
    return {'api_url': settings.onlyoffice_public_url.rstrip('/') + '/web-apps/apps/api/documents/api.js',
            'config': config}


def verify_callback(settings, body, authorization):
    token = body.get('token') or authorization.removeprefix('Bearer ').strip()
    if not token:
        raise HTTPException(403, 'Missing Office callback signature')
    try:
        signed = jwt.decode(token, settings.onlyoffice_jwt_secret.get_secret_value(),
                            algorithms=['HS256'], options={'verify_aud': False})
    except jwt.InvalidTokenError as exc:
        raise HTTPException(403, 'Invalid Office callback signature') from exc
    signed = signed.get('payload', signed)
    required = ('key', 'status', 'url') if body.get('status') == 2 else ('key', 'status')
    if not isinstance(signed, dict) or any(field not in signed for field in required):
        raise HTTPException(403, 'Incomplete Office callback signature')
    for field in required:
        if signed[field] != body.get(field):
            raise HTTPException(403, 'Office callback signature does not match')


def internal_download_url(settings, supplied):
    """Only permit the configured document server, even if a callback is tampered with."""
    parsed = urlsplit(supplied)
    internal = urlsplit(settings.onlyoffice_internal_url)
    public = urlsplit(settings.onlyoffice_public_url)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or
            parsed.password or (parsed.scheme, parsed.netloc) not in
            ((internal.scheme, internal.netloc), (public.scheme, public.netloc))):
        raise HTTPException(422, 'Invalid Office download URL')
    return urlunsplit((internal.scheme, internal.netloc, parsed.path, parsed.query, ''))


async def download_saved(settings, supplied):
    url = internal_download_url(settings, supplied)
    timeout = aiohttp.ClientTimeout(total=120)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, allow_redirects=False) as response:
                if response.status != 200:
                    raise HTTPException(502, 'Office server did not return the saved file')
                content = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):
                    content.extend(chunk)
                    if len(content) > MAX_OFFICE_BYTES:
                        raise HTTPException(413, 'Saved Office file is too large')
                return bytes(content)
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise HTTPException(502, 'Office server is unavailable') from exc
