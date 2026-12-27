from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from pwdlib import PasswordHash

from app.models import AccessToken, User

password_hash = PasswordHash.recommended()
dummy_hash = password_hash.hash('telehost-dummy-password')
oauth2 = OAuth2PasswordBearer(tokenUrl='api/v1/auth/login')
hash_slots = asyncio.Semaphore(4)


async def hash_password(password: str) -> str:
    async with hash_slots:
        return await asyncio.to_thread(password_hash.hash, password)


async def verify_password(password: str, encoded: str) -> bool:
    async with hash_slots:
        return await asyncio.to_thread(password_hash.verify, password, encoded)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def current_user(token: str = Depends(oauth2)) -> User:
    session = await AccessToken.get_or_none(digest=token_hash(token))
    if session is None or session.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(401, 'Invalid or expired token', headers={'WWW-Authenticate': 'Bearer'})
    user = await User.get_or_none(id=session.user_id)
    if user is None or user.status != 'approved':
        raise HTTPException(403, 'Account is not approved')
    return user


async def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, 'Administrator access required')
    return user
