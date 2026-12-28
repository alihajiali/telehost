from __future__ import annotations

from typing import Optional, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from tortoise.exceptions import IntegrityError
from tortoise.expressions import F
from tortoise.transactions import in_transaction

from app.models import User
from app.schemas import LoginCredentials, Registration, TokenInfo, UserInfo, UserStatusUpdate
from app.security import admin_user, current_user, dummy_hash, hash_password, create_access_token, verify_password

router = APIRouter(prefix='/api/v1/auth', tags=['Authentication'])
admin_router = APIRouter(prefix='/api/v1/admin', tags=['User management'], dependencies=[Depends(admin_user)])


@router.post('/register', response_model=UserInfo, status_code=201)
async def register(body: Registration):
    encoded = await hash_password(body.password.get_secret_value())
    try:
        return await User.create(username=body.username.lower(), password_hash=encoded, status='approved')
    except IntegrityError:
        raise HTTPException(409, 'Username already exists')


@router.post('/login', response_model=TokenInfo)
async def login(body: LoginCredentials, request: Request, response: Response):
    user = await User.get_or_none(username=body.username.lower())
    valid = await verify_password(body.password.get_secret_value(), user.password_hash if user else dummy_hash)
    if user is None or not valid:
        raise HTTPException(401, 'Invalid username or password', headers={'WWW-Authenticate': 'Bearer'})
    if user.status != 'approved':
        raise HTTPException(403, 'Account is awaiting approval, rejected, or suspended')
    settings = request.app.state.settings
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return TokenInfo(access_token=create_access_token(user, settings),
                     expires_in=settings.access_token_expire_minutes * 60)


@router.get('/me', response_model=UserInfo)
async def me(user: User = Depends(current_user)):
    return user


@router.post('/logout', status_code=204)
async def logout(user: User = Depends(current_user)):
    await User.filter(id=user.id).update(token_version=F('token_version') + 1)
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
        user.token_version += 1
        await user.save(using_db=connection, update_fields=['status', 'token_version'])
    return user
