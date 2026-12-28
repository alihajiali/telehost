import hashlib
import json
import unittest
from io import BytesIO
from unittest.mock import patch

from app.storage.bale import BaleStorage
from app.storage.base import RemoteObject, StorageError
from app.storage.manifest import object_message_ids


class MemoryBale(BaleStorage):
    chunk_bytes = 5

    def __init__(self):
        super().__init__(None, 'unused', '-1001')
        self.files = {}
        self.fetched = []

    async def _upload_one(self, file, filename, content_type):
        file_id = str(len(self.files) + 1)
        self.files[file_id] = file.read()
        return RemoteObject(file_id, len(self.files), chat_id='-1001')

    async def _download_one(self, remote_id, target, limit):
        self.fetched.append(remote_id)
        data = self.files[remote_id]
        if len(data) > limit:
            raise StorageError('Remote file exceeds size limit')
        target.write(data)
        return len(data)


class RangeStreamingTest(unittest.IsolatedAsyncioTestCase):
    async def test_encrypted_chunks_support_verified_mid_file_range(self):
        source = b'abcdefghijklmnopqrstuvwxyz'
        storage = MemoryBale()
        with patch('app.storage.bot_api.asyncio.sleep'):
            remote = await storage.upload(BytesIO(source), 'movie.mp4', 'video/mp4')
        self.assertEqual(len(storage.files), 6)
        self.assertEqual(object_message_ids(remote.file_id, remote.message_id), list(range(1, 7)))
        target = BytesIO()
        self.assertTrue(await storage.download_range(remote.file_id, target, 100, 7, 13))
        self.assertEqual(target.getvalue(), source[7:14])
        self.assertEqual(storage.fetched, ['2', '3'])
        storage.fetched.clear()
        target = BytesIO()
        await storage.download(remote.file_id, target, 100)
        self.assertEqual(hashlib.sha256(target.getvalue()).digest(), hashlib.sha256(source).digest())
        self.assertEqual(storage.fetched, list(storage.files))

    async def test_corrupted_selected_chunk_is_rejected(self):
        storage = MemoryBale()
        with patch('app.storage.bot_api.asyncio.sleep'):
            remote = await storage.upload(BytesIO(b'abcdefghijklmnop'), 'movie.mp4', 'video/mp4')
        storage.files['2'] = b'XXXXX'
        with self.assertRaisesRegex(StorageError, 'integrity check'):
            await storage.download_range(remote.file_id, BytesIO(), 100, 7, 10)

    async def test_legacy_larger_parts_remain_readable(self):
        storage = MemoryBale()
        storage.files = {'1': b'abcdef', '2': b'ghijkl'}
        manifest = storage.manifest_prefix + json.dumps([
            {'file_id': '1', 'message_id': 1, 'size': 6},
            {'file_id': '2', 'message_id': 2, 'size': 6},
        ])
        target = BytesIO()
        await storage.download(manifest, target, 100)
        self.assertEqual(target.getvalue(), b'abcdefghijkl')
        self.assertFalse(await storage.download_range(manifest, BytesIO(), 100, 7, 8))
