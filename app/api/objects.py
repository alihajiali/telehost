from __future__ import annotations
from typing import Optional

import hashlib
import logging
import secrets
from tempfile import SpooledTemporaryFile
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.background import BackgroundTask
from tortoise.exceptions import IntegrityError

from app.models import StoredObject
from app.schemas import DownloadRequest, ObjectInfo
from app.storage.base import StorageError

security = HTTPBearer()


def authorize(request: Request, credentials: HTTPAuthorizationCredentials = Depends(security)):
    expected = request.app.state.settings.api_key.get_secret_value()
    if not secrets.compare_digest(credentials.credentials, expected):
        raise HTTPException(401, 'Invalid API key')


router = APIRouter(prefix='/api/v1', dependencies=[Depends(authorize)])


def make_key(prefix: str, filename: str) -> str:
    parts = prefix.strip('/').split('/') if prefix.strip('/') else []
    if any(p in ('', '.', '..') for p in parts) or any(c in prefix for c in ('\\', '\x00', '\r', '\n')):
        raise HTTPException(422, 'Invalid prefix')
    if not filename or filename in ('.', '..') or any(c in filename for c in ('/', '\\', '\x00', '\r', '\n')):
        raise HTTPException(422, 'Invalid filename')
    key = '/'.join([*parts, filename])
    if len(filename) > 255 or len(key) > 700:
        raise HTTPException(422, 'Object key is too long')
    return key


@router.post('/objects', response_model=ObjectInfo, status_code=201)
async def upload(request: Request, file: UploadFile = File(...), prefix: str = Form(''), name: Optional[str] = Form(None)):
    filename = name if name is not None else (file.filename or 'file')
    key = make_key(prefix, filename)
    if await StoredObject.filter(key=key).exists():
        raise HTTPException(409, 'Object key already exists')
    settings = request.app.state.settings
    digest = hashlib.sha256()
    size = 0
    try:
        while chunk := await file.read(64 * 1024):
            size += len(chunk)
            if size > settings.max_file_bytes:
                raise HTTPException(413, 'File exceeds size limit')
            digest.update(chunk)
        await file.seek(0)
        content_type = 'application/octet-stream'
        remote = await request.app.state.storage.upload(file.file, filename, content_type)
        object_id = uuid4()
        try:
            return await StoredObject.create(
                id=object_id, key=key, filename=filename, content_type=content_type,
                size=size, sha256=digest.hexdigest(), remote_id=remote.file_id,
                remote_message_id=remote.message_id,
                download_url=f'{settings.public_base_url.rstrip("/")}/api/v1/objects/{object_id}/content',
            )
        except Exception as exc:
            try:
                await request.app.state.storage.delete(remote.message_id)
            except StorageError:
                logging.getLogger(__name__).error('Failed to clean up Telegram message %s', remote.message_id)
            if isinstance(exc, IntegrityError):
                raise HTTPException(409, 'Object key already exists') from exc
            raise
    finally:
        await file.close()


@router.get('/objects', response_model=list[ObjectInfo])
async def list_objects(prefix: str = '', limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    return await StoredObject.filter(key__startswith=prefix).order_by('key').offset(offset).limit(limit)


@router.get('/objects/{object_id}', response_model=ObjectInfo)
async def metadata(object_id: UUID):
    obj = await StoredObject.get_or_none(id=object_id)
    if obj is None:
        raise HTTPException(404, 'Object not found')
    return obj


async def content(request: Request, obj: StoredObject):
    target = SpooledTemporaryFile(max_size=1024 * 1024)
    try:
        await request.app.state.storage.download(obj.remote_id, target, request.app.state.settings.max_file_bytes)
        digest = hashlib.sha256()
        size = 0
        while chunk := target.read(64 * 1024):
            digest.update(chunk)
            size += len(chunk)
        if size != obj.size or digest.hexdigest() != obj.sha256:
            raise StorageError('Downloaded file failed integrity check')
        target.seek(0)
    except BaseException:
        target.close()
        raise

    def chunks():
        try:
            while chunk := target.read(64 * 1024):
                yield chunk
        finally:
            target.close()

    from urllib.parse import quote
    return StreamingResponse(chunks(), media_type=obj.content_type, headers={
        'Content-Disposition': f"attachment; filename*=UTF-8''{quote(obj.filename, safe='')}",
        'Content-Length': str(obj.size),
        'ETag': f'"{obj.sha256}"',
        'X-Content-Type-Options': 'nosniff',
    }, background=BackgroundTask(target.close))


@router.get('/objects/{object_id}/content')
async def download(object_id: UUID, request: Request):
    return await content(request, await metadata(object_id))


@router.post('/downloads')
async def download_link(body: DownloadRequest, request: Request):
    # Only resolve links issued by this service; never fetch arbitrary user URLs.
    base = request.app.state.settings.public_base_url.rstrip('/') + '/api/v1/objects/'
    if not body.url.startswith(base) or urlsplit(body.url).query or urlsplit(body.url).fragment:
        raise HTTPException(422, 'Use an object download URL issued by this service')
    tail = body.url[len(base):]
    try:
        object_id, suffix = tail.split('/')
        if suffix != 'content':
            raise ValueError
        parsed = UUID(object_id)
    except ValueError:
        raise HTTPException(422, 'Invalid object URL')
    return await content(request, await metadata(parsed))
