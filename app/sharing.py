"""Scoped, expiring read links using the existing JWT library."""
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import UUID

import jwt
from fastapi import HTTPException

from app.file_types import preview_info
from app.models import StoredObject, User
from app.schemas import PresignedURL


async def create_link(obj, user, settings, body):
    if obj.deleting or obj.trashed_at:
        raise HTTPException(409, 'Object deletion is pending')
    if body.mode == 'preview' and not preview_info(obj.filename)['kind']:
        raise HTTPException(415, 'Preview is unavailable for this format; use a download link')
    now = datetime.now(timezone.utc).replace(microsecond=0)
    expires_at = now + timedelta(seconds=body.expires_in)
    token = jwt.encode({
        'sub': str(obj.id), 'owner': str(user.id), 'ver': obj.share_version,
        'uv': user.token_version, 'digest': obj.sha256,
        'mode': body.mode, 'method': 'GET', 'purpose': 'file-share',
        'iat': now, 'exp': expires_at, 'iss': 'telehost', 'aud': 'telehost-share',
    }, settings.jwt_secret_key.get_secret_value(), algorithm='HS256')
    return PresignedURL(
        url=f'{settings.public_base_url.rstrip("/")}/shared/{obj.id}?' + urlencode({'token': token}),
        expires_in=body.expires_in, expires_at=expires_at, mode=body.mode)


async def resolve_link(request, object_id, token):
    invalid = HTTPException(403, 'Invalid, expired, or revoked share link', headers={
        'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})
    try:
        payload = jwt.decode(token, request.app.state.settings.jwt_secret_key.get_secret_value(),
                             algorithms=['HS256'], issuer='telehost', audience='telehost-share',
                             options={'require': ['sub', 'owner', 'ver', 'uv', 'digest', 'mode', 'method',
                                                  'purpose', 'iat', 'exp', 'iss', 'aud']})
        signed_id, owner_id = UUID(payload['sub']), UUID(payload['owner'])
        if signed_id != object_id or payload['purpose'] != 'file-share' or payload['method'] != 'GET':
            raise invalid
        if payload['mode'] not in ('download', 'preview') or type(payload['ver']) is not int or type(payload['uv']) is not int:
            raise invalid
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError) as exc:
        raise invalid from exc
    obj = await StoredObject.get_or_none(id=object_id, owner_id=owner_id)
    owner = await User.get_or_none(id=owner_id, status='approved')
    if obj is None or obj.deleting or obj.trashed_at or owner is None or obj.share_version != payload['ver'] or owner.token_version != payload['uv'] or obj.sha256 != payload['digest']:
        raise invalid
    return obj, payload['mode']
