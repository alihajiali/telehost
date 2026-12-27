from __future__ import annotations
from typing import Optional

import asyncio

import aiohttp
from app.storage.base import RemoteObject, StorageError


class TelegramStorage:
    def __init__(self, session: aiohttp.ClientSession, token: str, chat_id: str, proxy: Optional[str] = None):
        self.session = session
        self.proxy = proxy
        self.chat_id = chat_id
        self.api = f'https://api.telegram.org/bot{token}'
        self.files = f'https://api.telegram.org/file/bot{token}'

    async def _call(self, method, data):
        try:
            async with self.session.post(f'{self.api}/{method}', data=data, proxy=self.proxy) as response:
                payload = await response.json()
                if response.status != 200 or not payload.get('ok'):
                    raise StorageError('Telegram request failed')
                return payload['result']
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise StorageError('Telegram is unavailable') from exc

    async def upload(self, file, filename, content_type):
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
            return RemoteObject(result['document']['file_id'], result['message_id'])
        except (KeyError, TypeError) as exc:
            raise StorageError('Unexpected Telegram response') from exc

    async def download(self, remote_id, target, limit):
        result = await self._call('getFile', {'file_id': remote_id})
        path = result.get('file_path')
        if not path or path.startswith('/') or '..' in path.split('/'):
            raise StorageError('Invalid Telegram file path')
        try:
            async with self.session.get(f'{self.files}/{path}', allow_redirects=False, proxy=self.proxy) as response:
                if response.status != 200:
                    raise StorageError('Telegram download failed')
                size = 0
                async for chunk in response.content.iter_chunked(64 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise StorageError('Remote file exceeds size limit')
                    target.write(chunk)
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise StorageError('Telegram download failed') from exc
        target.seek(0)

    async def delete(self, message_id):
        await self._call('deleteMessage', {'chat_id': self.chat_id, 'message_id': message_id})
