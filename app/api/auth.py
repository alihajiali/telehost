from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.models import AccessToken, User
from app.schemas import Registration, TokenInfo, UserInfo, UserStatusUpdate
from app.security import admin_user, current_user, dummy_hash, hash_password, oauth2, token_hash, verify_password

router = APIRouter(prefix='/api/v1/auth', tags=['Authentication'])
admin_router = APIRouter(prefix='/api/v1/admin', tags=['User management'], dependencies=[Depends(admin_user)])


@router.post('/register', response_model=UserInfo, status_code=201)
async def register(body: Registration):
    encoded = await hash_password(body.password.get_secret_value())
    try:
        return await User.create(username=body.username.lower(), password_hash=encoded)
    except IntegrityError:
        raise HTTPException(409, 'Username already exists')


@router.post('/login', response_model=TokenInfo)
async def login(request: Request, response: Response, form: OAuth2PasswordRequestForm = Depends()):
    # Bound input before running the expensive password verification.
    if not 3 <= len(form.username) <= 64 or not 1 <= len(form.password) <= 128:
        raise HTTPException(401, 'Invalid username or password', headers={'WWW-Authenticate': 'Bearer'})
    user = await User.get_or_none(username=form.username.lower())
    valid = await verify_password(form.password, user.password_hash if user else dummy_hash)
    if user is None or not valid:
        raise HTTPException(401, 'Invalid username or password', headers={'WWW-Authenticate': 'Bearer'})
    if user.status != 'approved':
        raise HTTPException(403, 'Account is awaiting approval, rejected, or suspended')
    now = datetime.now(timezone.utc)
    lifetime = request.app.state.settings.access_token_expire_minutes * 60
    token = secrets.token_urlsafe(32)
    await AccessToken.filter(expires_at__lte=now).delete()
    await AccessToken.create(user=user, digest=token_hash(token), expires_at=now + timedelta(seconds=lifetime))
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return TokenInfo(access_token=token, expires_in=lifetime)


@router.get('/me', response_model=UserInfo)
async def me(user: User = Depends(current_user)):
    return user


@router.post('/logout', status_code=204)
async def logout(token: str = Depends(oauth2), user: User = Depends(current_user)):
    await AccessToken.filter(digest=token_hash(token), user_id=user.id).delete()
    return Response(status_code=204)


@admin_router.get('/users', response_model=list[UserInfo])
async def users(status: Optional[Literal['pending', 'approved', 'rejected', 'suspended']] = None,
                limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    query = User.all()
    if status:
        query = query.filter(status=status)
    return await query.order_by('created_at', 'id').offset(offset).limit(limit)


@admin_router.patch('/users/{user_id}/status', response_model=UserInfo)
async def change_status(user_id: UUID, body: UserStatusUpdate, admin: User = Depends(admin_user)):
    async with in_transaction() as connection:
        user = await User.filter(id=user_id).using_db(connection).select_for_update().first()
        if user is None:
            raise HTTPException(404, 'User not found')
        if user.is_admin:
            raise HTTPException(409, 'Administrator accounts cannot be suspended or rejected through this endpoint')
        user.status = body.status
        await user.save(using_db=connection, update_fields=['status'])
        # Re-approval never restores old sessions.
        await AccessToken.filter(user_id=user.id).using_db(connection).delete()
    return user
