from __future__ import annotations
from typing import Optional, Literal

import asyncio
import hashlib
import logging
import re
from datetime import datetime, timezone
from tempfile import SpooledTemporaryFile
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from starlette.background import BackgroundTask
from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.file_types import file_media_type
from app.models import StoredObject, User
from app.models import Bucket
from app.api.buckets import default_bucket, owned_bucket
from app.security import current_user
from app.schemas import DownloadRequest, ObjectInfo, ObjectRename, VisibilityUpdate, StarUpdate, TrashUpdate, OfficeCopy, OfficeCreate
from app.office import edit_office, office_kind, create_office, MAX_OFFICE_BYTES
from app.onlyoffice import (editor_configuration, enabled as onlyoffice_enabled,
                            verify_exchange, verify_callback, download_saved)
from app.office import inspect_office
from app.storage.base import StorageError
from app.storage.bot_api import BotAPIStorage
from app.storage.manifest import object_message_ids

router = APIRouter(prefix='/api/v1', tags=['Objects'])


@router.get('/objects/{object_id}/office-editor')
async def office_editor(object_id: UUID, request: Request, user: User = Depends(current_user)):
    obj = await metadata(object_id, user)
    if obj.deleting or obj.trashed_at or not office_kind(obj.filename):
        raise HTTPException(422, 'Office editor is unavailable for this file')
    result = editor_configuration(request.app.state.settings, obj, user)
    if result is None:
        raise HTTPException(503, 'Office editor is not configured')
    return result


@router.get('/office/transfer/{object_id}')
async def office_transfer(object_id: UUID, token: str, request: Request):
    obj = await StoredObject.get_or_none(id=object_id)
    if obj is None or obj.deleting or obj.trashed_at or not office_kind(obj.filename):
        raise HTTPException(404, 'Document not found')
    verify_exchange(request.app.state.settings, token, obj, 'read')
    if obj.size > MAX_OFFICE_BYTES:
        raise HTTPException(413, 'Office document is too large')
    target = await fetch_object(request, obj)
    try:
        data = await asyncio.to_thread(target.read, MAX_OFFICE_BYTES + 1)
    finally:
        target.close()
    if len(data) > MAX_OFFICE_BYTES:
        raise HTTPException(413, 'Office document is too large')
    return Response(data, media_type=file_media_type(obj.filename),
                    headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})


@router.post('/office/callback/{object_id}')
async def office_callback(object_id: UUID, token: str, request: Request):
    settings = request.app.state.settings
    if not onlyoffice_enabled(settings):
        raise HTTPException(503, 'Office editor is not configured')
    raw = await request.body()
    if len(raw) > 64 * 1024:
        raise HTTPException(413, 'Office callback is too large')
    try:
        import json
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError('Invalid callback')
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(400, 'Invalid Office callback') from exc
    verify_callback(settings, body, request.headers.get('authorization', ''))
    obj = await StoredObject.get_or_none(id=object_id)
    if obj is None or obj.deleting or obj.trashed_at or not office_kind(obj.filename):
        raise HTTPException(404, 'Document not found')
    claim = verify_exchange(settings, token, obj, 'save')
    if body.get('key') != claim['key']:
        raise HTTPException(403, 'Office document key does not match')
    if body.get('status') != 2:
        return {'error': 0}
    if not isinstance(body.get('url'), str):
        raise HTTPException(422, 'Office download URL is missing')
    owner = await User.get_or_none(id=obj.owner_id, status='approved')
    if owner is None:
        raise HTTPException(403, 'Document owner is unavailable')
    stem, dot, extension = obj.filename.rpartition('.')
    name = f'{stem or obj.filename} (edited-{claim["key"][:12]}){dot}{extension}'
    if await StoredObject.filter(bucket_id=obj.bucket_id, key=make_key(obj.key.rpartition('/')[0], name)).exists():
        return {'error': 0}
    data = await download_saved(settings, body['url'])
    await asyncio.to_thread(inspect_office, data, obj.filename)
    temp = SpooledTemporaryFile(max_size=1024 * 1024)
    temp.write(data)
    temp.seek(0)
    await upload(request, UploadFile(file=temp, filename=name),
                 prefix=obj.key.rpartition('/')[0], name=name, user=owner,
                 bucket_id=obj.bucket_id, visibility='private')
    return {'error': 0}


@router.post('/office/create', response_model=ObjectInfo, status_code=201)
async def new_office(body: OfficeCreate, request: Request, user: User = Depends(current_user)):
    label, extension = {'word': ('سند جدید', 'docx'), 'sheet': ('صفحه جدید', 'xlsx'),
                        'slides': ('ارائه جدید', 'pptx')}[body.kind]
    name = f'{label} {uuid4().hex[:6]}.{extension}'
    temp = SpooledTemporaryFile(max_size=1024 * 1024)
    temp.write(create_office(body.kind))
    temp.seek(0)
    return await upload(request, UploadFile(file=temp, filename=name), prefix=body.prefix,
                        name=name, user=user, bucket_id=body.bucket_id, visibility='private')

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
async def upload(request: Request, file: UploadFile = File(...), prefix: str = Form(''), name: Optional[str] = Form(None), user: User = Depends(current_user),
                 bucket_id: Optional[UUID] = Form(None), visibility: Literal['private', 'public'] = Form('private')):
    bucket = await owned_bucket(bucket_id, user) if bucket_id else await default_bucket(user)
    filename = name if name is not None else (file.filename or 'file')
    key = make_key(prefix, filename)
    if await StoredObject.filter(bucket_id=bucket.id, key=key).exists():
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
        content_type = file_media_type(filename)
        remote = await request.app.state.storage.upload(file.file, filename, 'application/octet-stream')
        object_id = uuid4()
        try:
            async with in_transaction() as connection:
                # Serialize final insertion with empty-bucket deletion.
                existing = await Bucket.filter(id=bucket.id, owner_id=user.id).using_db(connection).select_for_update().first()
                if existing is None:
                    raise HTTPException(404, 'Bucket was deleted during upload')
                return await StoredObject.create(
                    id=object_id, owner_id=user.id, bucket_id=bucket.id, visibility=visibility,
                    key=key, filename=filename, content_type=content_type, backend=settings.storage_backend,
                    size=size, sha256=digest.hexdigest(), remote_id=remote.file_id,
                    remote_message_id=remote.message_id,
                    remote_chat_id=remote.chat_id,
                    download_url=f'{settings.public_base_url.rstrip("/")}/api/v1/objects/{object_id}/content',
                    using_db=connection,
                )
        except Exception as exc:
            for message_id in remote.message_ids or (remote.message_id,):
                try:
                    if isinstance(request.app.state.storage, BotAPIStorage):
                        if remote.chat_id is None:
                            logging.getLogger(__name__).error('Cannot clean up remote message %s without its original chat', message_id)
                            continue
                        await request.app.state.storage.delete(message_id, chat_id=remote.chat_id)
                    else:
                        await request.app.state.storage.delete(message_id)
                except StorageError:
                    logging.getLogger(__name__).error('Failed to clean up remote message %s', message_id)
            if isinstance(exc, IntegrityError):
                raise HTTPException(409, 'Object key already exists') from exc
            raise
    finally:
        await file.close()


@router.get('/objects', response_model=list[ObjectInfo])
async def list_objects(prefix: str = '', limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0), user: User = Depends(current_user), bucket_id: Optional[UUID] = None,
                       q: str = Query('', max_length=200), view: Literal['all', 'recent', 'starred', 'shared', 'trash', 'storage'] = 'all'):
    query = StoredObject.filter(owner_id=user.id, key__startswith=prefix, key__icontains=q)
    query = query.filter(trashed_at__not_isnull=True) if view == 'trash' else query.filter(trashed_at=None)
    if view == 'starred': query = query.filter(starred=True)
    if view == 'shared': query = query.filter(visibility='public')
    if bucket_id:
        await owned_bucket(bucket_id, user)
        query = query.filter(bucket_id=bucket_id)
    order = '-size' if view == 'storage' else '-created_at' if view == 'recent' else 'key'
    return await query.order_by(order, 'id').offset(offset).limit(limit)


@router.get('/objects/{object_id}', response_model=ObjectInfo)
async def metadata(object_id: UUID, user: User = Depends(current_user)):
    obj = await StoredObject.get_or_none(id=object_id, owner_id=user.id)
    if obj is None:
        raise HTTPException(404, 'Object not found')
    return obj


@router.post('/objects/{object_id}/office-copy', response_model=ObjectInfo, status_code=201)
async def office_copy(object_id: UUID, body: OfficeCopy, request: Request, user: User = Depends(current_user)):
    obj = await metadata(object_id, user)
    if obj.deleting or obj.trashed_at or not office_kind(obj.filename):
        raise HTTPException(422, 'Office quick editor is unavailable for this file')
    if obj.size > MAX_OFFICE_BYTES:
        raise HTTPException(413, 'Office document is too large for quick editing')
    original = await fetch_object(request, obj)
    try:
        data = await asyncio.to_thread(original.read, MAX_OFFICE_BYTES + 1)
    finally:
        original.close()
    edited = await asyncio.to_thread(edit_office, data, obj.filename, body.changes)
    stem, dot, extension = obj.filename.rpartition('.')
    name = f'{stem or obj.filename} (edited-{uuid4().hex[:6]}){dot}{extension}'
    temp = SpooledTemporaryFile(max_size=1024 * 1024)
    temp.write(edited)
    temp.seek(0)
    return await upload(request, UploadFile(file=temp, filename=name),
                        prefix=obj.key.rpartition('/')[0], name=name, user=user,
                        bucket_id=obj.bucket_id, visibility='private')


@router.patch('/objects/{object_id}', response_model=ObjectInfo)
async def rename(object_id: UUID, body: ObjectRename, user: User = Depends(current_user)):
    async with in_transaction() as connection:
        obj = await StoredObject.filter(id=object_id, owner_id=user.id).using_db(connection).select_for_update().first()
        if obj is None:
            raise HTTPException(404, 'Object not found')
        if obj.deleting or obj.trashed_at:
            raise HTTPException(409, 'Object deletion is pending; retry deletion first')
        prefix = obj.key.rpartition('/')[0] if body.prefix is None else body.prefix
        key = make_key(prefix, body.name)
        target_bucket = obj.bucket_id
        if body.bucket_id is not None:
            target_bucket = (await owned_bucket(body.bucket_id, user)).id
        if obj.key == key and obj.bucket_id == target_bucket:
            return obj
        obj.key, obj.filename = key, body.name
        obj.bucket_id = target_bucket
        obj.content_type = file_media_type(body.name)
        obj.share_version += 1
        try:
            await obj.save(using_db=connection, update_fields=['bucket_id', 'key', 'filename', 'content_type', 'share_version'])
        except IntegrityError:
            raise HTTPException(409, 'Object key already exists')
    return obj


@router.patch('/objects/{object_id}/star', response_model=ObjectInfo)
async def star(object_id: UUID, body: StarUpdate, user: User = Depends(current_user)):
    obj = await metadata(object_id, user)
    obj.starred = body.starred
    await obj.save(update_fields=['starred'])
    return obj


@router.patch('/objects/{object_id}/trash', response_model=ObjectInfo)
async def trash(object_id: UUID, body: TrashUpdate, user: User = Depends(current_user)):
    async with in_transaction() as connection:
        obj = await StoredObject.filter(id=object_id, owner_id=user.id).using_db(connection).select_for_update().first()
        if obj is None: raise HTTPException(404, 'Object not found')
        if obj.deleting: raise HTTPException(409, 'Object deletion is pending')
        obj.trashed_at = datetime.now(timezone.utc) if body.trashed else None
        obj.share_version += 1
        await obj.save(using_db=connection, update_fields=['trashed_at', 'share_version'])
    return obj


@router.delete('/objects/{object_id}', status_code=204)
async def delete(object_id: UUID, request: Request, user: User = Depends(current_user)):
    # Commit the inaccessible state before making irreversible remote calls.
    async with in_transaction() as connection:
        obj = await StoredObject.filter(id=object_id, owner_id=user.id).using_db(connection).select_for_update().first()
        if obj is None:
            raise HTTPException(404, 'Object not found')
        backend = request.app.state.storages.get(obj.backend)
        if backend is None:
            raise HTTPException(503, 'Storage service is unavailable')
        if isinstance(backend, BotAPIStorage) and obj.remote_chat_id is None:
            original_chat = getattr(request.app.state.settings, f'legacy_delete_{obj.backend}_chat_id', None)
            if not original_chat:
                raise HTTPException(409, 'Original chat is unknown; configure the verified legacy deletion destination',
                                    headers={'X-Deletion-State': 'destination-required', 'Cache-Control': 'no-store'})
            obj.remote_chat_id = original_chat
            await obj.save(using_db=connection, update_fields=['remote_chat_id'])
        if not obj.deleting:
            obj.delete_message_ids = object_message_ids(obj.remote_id, obj.remote_message_id)
            obj.deleting, obj.visibility = True, 'private'
            obj.share_version += 1
            await obj.save(using_db=connection, update_fields=['deleting', 'visibility', 'share_version', 'delete_message_ids'])

    # Serialize retries on the object, and retain only messages still requiring cleanup.
    pending = []
    async with in_transaction() as connection:
        obj = await StoredObject.filter(id=object_id, owner_id=user.id).using_db(connection).select_for_update().first()
        if obj is None:
            return Response(status_code=204)
        for message_id in obj.delete_message_ids or []:
            try:
                if isinstance(backend, BotAPIStorage):
                    await backend.delete(message_id, chat_id=obj.remote_chat_id)
                else:
                    await backend.delete(message_id)
            except StorageError:
                pending.append(message_id)
        if pending:
            obj.delete_message_ids = pending
            await obj.save(using_db=connection, update_fields=['delete_message_ids'])
        else:
            await obj.delete(using_db=connection)
    if pending:
        raise HTTPException(502, 'Remote deletion is pending; retry DELETE to finish cleanup',
                            headers={'Cache-Control': 'no-store', 'X-Deletion-State': 'pending'})
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})


@router.patch('/objects/{object_id}/visibility', response_model=ObjectInfo)
async def change_visibility(object_id: UUID, body: VisibilityUpdate, user: User = Depends(current_user)):
    async with in_transaction() as connection:
        obj = await StoredObject.filter(id=object_id, owner_id=user.id).using_db(connection).select_for_update().first()
        if obj is None:
            raise HTTPException(404, 'Object not found')
        if obj.deleting or obj.trashed_at:
            raise HTTPException(409, 'Object deletion is pending')
        changed = obj.visibility != body.visibility or (body.public_access is not None and obj.public_access != body.public_access)
        obj.visibility = body.visibility
        if body.public_access is not None:
            obj.public_access = body.public_access
        if changed:
            obj.share_version += 1
        await obj.save(using_db=connection, update_fields=['visibility', 'public_access', 'share_version'])
    return obj


def verify_download(target, expected_size: int, expected_sha256: str):
    digest = hashlib.sha256()
    size = 0
    while chunk := target.read(64 * 1024):
        digest.update(chunk)
        size += len(chunk)
    if size != expected_size or digest.hexdigest() != expected_sha256:
        raise StorageError('Downloaded file failed integrity check')
    target.seek(0)


async def fetch_object(request: Request, obj: StoredObject):
    if obj.deleting or obj.trashed_at:
        raise HTTPException(404, 'Object deletion is pending', headers={'Cache-Control': 'no-store'})
    backend = request.app.state.storages.get(obj.backend)
    if backend is None:
        raise HTTPException(503, 'Storage service is unavailable')
    target = SpooledTemporaryFile(max_size=1024 * 1024)
    try:
        await backend.download(obj.remote_id, target, request.app.state.settings.max_file_bytes)
        await asyncio.to_thread(verify_download, target, obj.size, obj.sha256)
        return target
    except BaseException:
        target.close()
        raise


def byte_range(header: str, size: int):
    match = re.fullmatch(r'bytes=(\d*)-(\d*)', header)
    invalid = HTTPException(416, 'Requested range is not satisfiable', headers={
        'Content-Range': f'bytes */{size}', 'Cache-Control': 'private, no-store', 'Accept-Ranges': 'bytes'})
    if not match or size == 0:
        raise invalid
    first, last = match.groups()
    # Bound conversion before int() for untrusted, arbitrarily long range values.
    if not first and not last or len(first) > 20 or len(last) > 20:
        raise invalid
    if not first:
        suffix = int(last)
        if suffix == 0:
            raise invalid
        return max(0, size - suffix), size - 1
    start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start >= size or start > end:
        raise invalid
    return start, end


async def content(request: Request, obj: StoredObject, *, inline=False, media_type=None):
    if obj.deleting or obj.trashed_at:
        raise HTTPException(404, 'Object deletion is pending', headers={'Cache-Control': 'no-store'})
    from urllib.parse import quote
    etag = f'"{obj.sha256}"'
    headers = {
        'Content-Disposition': f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(obj.filename, safe='')}",
        'Content-Length': str(obj.size), 'ETag': etag, 'Accept-Ranges': 'bytes',
        'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store',
        'Referrer-Policy': 'no-referrer',
    }
    if inline:
        # Native PDF viewers can be blocked by CSP/iframe sandbox. Other inline
        # formats remain sandboxed; HTML and SVG are only exposed as text/plain.
        policy = "default-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
        headers['Content-Security-Policy'] = policy if media_type == 'application/pdf' else 'sandbox; ' + policy
    media_type = media_type or obj.content_type
    status_code, start, end = 200, 0, obj.size - 1
    range_header = request.headers.get('range')
    if range_header and request.headers.get('if-range', etag) == etag and request.method != 'HEAD':
        start, end = byte_range(range_header, obj.size)
        if inline and media_type.startswith(('video/', 'audio/')):
            end = min(end, start + 5_000_000 - 1)
        status_code = 206
        headers['Content-Range'] = f'bytes {start}-{end}/{obj.size}'
        headers['Content-Length'] = str(end - start + 1)
    if request.method == 'HEAD':
        return Response(media_type=media_type, headers=headers)
    target = None
    partial = False
    if status_code == 206:
        backend = request.app.state.storages.get(obj.backend)
        if backend is None:
            raise HTTPException(503, 'Storage service is unavailable')
        if hasattr(backend, 'download_range'):
            target = SpooledTemporaryFile(max_size=1024 * 1024)
            try:
                partial = await backend.download_range(obj.remote_id, target,
                                                       request.app.state.settings.max_file_bytes, start, end)
                if partial and target.seek(0, 2) != end - start + 1:
                    raise StorageError('Downloaded range has an incorrect size')
            except BaseException:
                target.close()
                raise
            if not partial:
                target.close()
                target = None
    if target is None:
        target = await fetch_object(request, obj)
    try:
        target.seek(0 if partial else start)
    except BaseException:
        target.close()
        raise

    def chunks():
        remaining = end - start + 1
        try:
            while remaining > 0:
                chunk = target.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
        finally:
            target.close()

    return StreamingResponse(chunks(), status_code=status_code, media_type=media_type,
                             headers=headers, background=BackgroundTask(target.close))


@router.head('/objects/{object_id}/content', include_in_schema=False)
@router.get('/objects/{object_id}/content')
async def download(object_id: UUID, request: Request, user: User = Depends(current_user)):
    return await content(request, await metadata(object_id, user))


@router.head('/objects/{object_id}/preview', include_in_schema=False)
@router.get('/objects/{object_id}/preview')
async def preview(object_id: UUID, request: Request, user: User = Depends(current_user)):
    from app.previews import inline_content
    return await inline_content(request, await metadata(object_id, user))


@router.post('/downloads')
async def download_link(body: DownloadRequest, request: Request, user: User = Depends(current_user)):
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
    return await content(request, await metadata(parsed, user))
