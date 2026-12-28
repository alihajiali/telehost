from __future__ import annotations
from typing import Optional

import asyncio
import json
import logging
import re
from tempfile import SpooledTemporaryFile
from urllib.parse import quote

import aiohttp
from app.storage.base import RemoteObject, StorageError


class BotAPIStorage:
    name: str
    origin: str
    chunk_bytes = 20_000_000
    manifest_prefix = "telehost:chunks:v1:"

    def __init__(self, session: aiohttp.ClientSession, token: str, chat_id: str, proxy: Optional[str] = None):
        self.session = session
        self.proxy = proxy
        self.chat_id = chat_id
        self.api = f'{self.origin}/bot{token}'
        self.files = f'{self.origin}/file/bot{token}'

    async def _call(self, method, data):
        try:
            async with self.session.post(f'{self.api}/{method}', data=data, proxy=self.proxy) as response:
                payload = await response.json()
                if (method == 'deleteMessage' and response.status == 400 and isinstance(payload, dict)
                        and not payload.get('ok') and isinstance(payload.get('description'), str)
                        and payload['description'].lower().removeprefix('bad request: ').strip()
                        in ('message to delete not found', 'message not found')):
                    # A retry after an interrupted request may find a message already removed.
                    return True
                if response.status != 200 or not isinstance(payload, dict) or not payload.get('ok') or 'result' not in payload:
                    code = payload.get('error_code') if isinstance(payload, dict) else None
                    description = payload.get('description') if isinstance(payload, dict) else None
                    logging.getLogger(__name__).warning('%s %s failed: HTTP %s, code %s, description %r',
                                                        self.name, method, response.status, code, description)
                    detail = f'HTTP {response.status}'
                    if isinstance(code, int):
                        detail += f', API {code}'
                    if response.status == 413 or code == 413:
                        detail += ' (file part exceeds messenger limit)'
                    raise StorageError(f'{self.name} {method} failed ({detail})')
                return payload['result']
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            raise StorageError(f'{self.name} is unavailable') from exc

    async def upload(self, file, filename, content_type):
        # Keep the original name and MIME only in StoredObject metadata. Bot APIs
        # receive an opaque document so their file-type filters cannot reject it.
        filename, content_type = 'telehost-data.bin', 'application/octet-stream'
        size = await asyncio.to_thread(file.seek, 0, 2)
        await asyncio.to_thread(file.seek, 0)
        if size <= self.chunk_bytes:
            return await self._upload_one(file, filename, content_type)

        parts = []
        try:
            count = (size + self.chunk_bytes - 1) // self.chunk_bytes
            for index in range(count):
                if index:
                    # Respect per-chat bot API pacing between part uploads.
                    await asyncio.sleep(1.05)
                with SpooledTemporaryFile(max_size=1024 * 1024) as part:
                    part_size = await asyncio.to_thread(self._copy_part, file, part)
                    if part_size == 0:
                        raise StorageError('Unexpected end of uploaded file')
                    remote = await self._upload_one(part, f'telehost-part-{index + 1:04d}-of-{count:04d}.bin', content_type)
                    parts.append({'file_id': remote.file_id, 'message_id': remote.message_id, 'size': part_size,
                                  'chat_id': remote.chat_id})
                    if len({part['chat_id'] for part in parts}) > 1:
                        raise StorageError('Storage destination changed during upload')
            if sum(part['size'] for part in parts) != size:
                raise StorageError('Uploaded file size changed during transfer')
        except BaseException:
            for part in parts:
                try:
                    await self.delete(part['message_id'], chat_id=part.get('chat_id'))
                except StorageError:
                    logging.getLogger(__name__).error('Failed to clean up uploaded part %s', part['message_id'])
            raise
        manifest = self.manifest_prefix + json.dumps(parts, separators=(',', ':'))
        return RemoteObject(manifest, parts[0]['message_id'], tuple(part['message_id'] for part in parts),
                            chat_id=parts[0]['chat_id'])

    def _copy_part(self, source, target):
        size = 0
        while size < self.chunk_bytes:
            chunk = source.read(min(64 * 1024, self.chunk_bytes - size))
            if not chunk:
                break
            target.write(chunk)
            size += len(chunk)
        target.seek(0)
        return size

    async def download(self, remote_id, target, limit):
        if not remote_id.startswith(self.manifest_prefix):
            await self._download_one(remote_id, target, limit)
        else:
            try:
                parts = json.loads(remote_id[len(self.manifest_prefix):])
                if not isinstance(parts, list) or not parts:
                    raise ValueError
                total = 0
                for part in parts:
                    if (not isinstance(part, dict) or not isinstance(part.get('file_id'), str)
                            or not part['file_id'] or type(part.get('size')) is not int
                            or not 1 <= part['size'] <= self.chunk_bytes):
                        raise ValueError
                    total += part['size']
                if total > limit:
                    raise StorageError('Remote file exceeds size limit')
            except (ValueError, TypeError) as exc:
                raise StorageError('Invalid file part manifest') from exc
            for part in parts:
                received = await self._download_one(part['file_id'], target, part['size'])
                if received != part['size']:
                    raise StorageError('Downloaded part has an incorrect size')
        await asyncio.to_thread(target.seek, 0)

    async def _upload_one(self, file, filename, content_type):
        form = aiohttp.FormData()
        form.add_field('chat_id', self.chat_id)
        # Starlette's SpooledTemporaryFile is not an aiohttp IOBase payload
        # on Python 3.9. Stream chunks and leave ownership with UploadFile.
        async def chunks():
            while True:
                chunk = await asyncio.to_thread(file.read, 64 * 1024)
                if not chunk:
                    break
                yield chunk

        form.add_field('document', chunks(), filename=filename, content_type=content_type)
        result = await self._call('sendDocument', form)
        try:
            chat = result.get('chat', {})
            chat_id = str(chat.get('id', self.chat_id)) if isinstance(chat, dict) else str(self.chat_id)
            # Numeric IDs survive channel username changes; don't persist mutable usernames.
            chat_id = chat_id if re.fullmatch(r'-?[0-9]+', chat_id) else None
            return RemoteObject(result['document']['file_id'], result['message_id'], chat_id=chat_id)
        except (KeyError, TypeError) as exc:
            raise StorageError(f'Unexpected {self.name} response') from exc

    async def _download_one(self, remote_id, target, limit):
        result = await self._call('getFile', {'file_id': remote_id})
        path = result.get('file_path') if isinstance(result, dict) else None
        if not isinstance(path, str) or not path or path.startswith('/') or any(p in ('.', '..') for p in path.split('/')):
            raise StorageError(f'Invalid {self.name} file path')
        try:
            async with self.session.get(f'{self.files}/{quote(path, safe="/")}', allow_redirects=False, proxy=self.proxy) as response:
                if response.status != 200:
                    raise StorageError(f'{self.name} download failed')
                size = 0
                async for chunk in response.content.iter_chunked(64 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise StorageError('Remote file exceeds size limit')
                    await asyncio.to_thread(target.write, chunk)
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise StorageError(f'{self.name} download failed') from exc
        return size

    async def delete(self, message_id, *, chat_id=None):
        await self._call('deleteMessage', {'chat_id': chat_id if chat_id is not None else self.chat_id,
                                         'message_id': message_id})
