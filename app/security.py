from __future__ import annotations

import asyncio
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash

from app.models import User

password_hash = PasswordHash.recommended()
dummy_hash = password_hash.hash('telehost-dummy-password')
bearer = HTTPBearer(auto_error=False, bearerFormat='JWT')
hash_slots = asyncio.Semaphore(4)


async def hash_password(password: str) -> str:
    async with hash_slots:
        return await asyncio.to_thread(password_hash.hash, password)


async def verify_password(password: str, encoded: str) -> bool:
    async with hash_slots:
        return await asyncio.to_thread(password_hash.verify, password, encoded)


def create_access_token(user: User, settings) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({
        'sub': str(user.id),
        'iat': now,
        'exp': now + timedelta(minutes=settings.access_token_expire_minutes),
        'iss': 'telehost',
        'aud': 'telehost-api',
        'ver': user.token_version,
    }, settings.jwt_secret_key.get_secret_value(), algorithm='HS256')


async def current_user(request: Request,
                       credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer)) -> User:
    unauthorized = HTTPException(401, 'Invalid or expired token', headers={'WWW-Authenticate': 'Bearer'})
    if credentials is None and request.cookies.get('console_session'):
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            require_csrf(request)
        credentials = HTTPAuthorizationCredentials(scheme='Bearer', credentials=request.cookies['console_session'])
    if credentials is None:
        raise unauthorized
    try:
        payload = jwt.decode(
            credentials.credentials,
            request.app.state.settings.jwt_secret_key.get_secret_value(),
            algorithms=['HS256'], issuer='telehost', audience='telehost-api',
            options={'require': ['sub', 'exp', 'iat', 'iss', 'aud', 'ver']},
        )
        user_id = UUID(payload['sub'])
        version = payload['ver']
        if type(version) is not int:
            raise unauthorized
    except (jwt.InvalidTokenError, ValueError, TypeError, KeyError) as exc:
        raise unauthorized from exc
    user = await User.get_or_none(id=user_id)
    if user is None or user.token_version != version:
        raise unauthorized
    if user.status != 'approved':
        raise HTTPException(403, 'Account is not approved')
    return user


def require_csrf(request: Request):
    expected = request.cookies.get('console_csrf', '')
    actual = request.headers.get('x-csrf-token', '')
    if not expected or not secrets.compare_digest(expected.encode(), actual.encode()):
        raise HTTPException(403, 'Invalid form token; reload the page')


async def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, 'Administrator access required')
    return user
