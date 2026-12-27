import hashlib
import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_console import ConsoleCase, MemoryStorage
from app.database import initialize_database
from app.models import Bucket, StoredObject
from app.storage.base import RemoteObject, StorageError
from app.storage.bot_api import BotAPIStorage
from app.storage.manifest import MANIFEST_PREFIX, object_message_ids


class ManagementTest(ConsoleCase):
    async def signed_url(self, obj):
        result = await self.client.post(f"/api/v1/objects/{obj['id']}/presign", headers=self.headers(), json={})
        self.assertEqual(result.status_code, 200)
        return result.json()['url']

    async def test_rename_preserves_content_identity_and_revokes_old_signed_links(self):
        obj = (await self.api_upload(prefix='docs/2026', name='old.txt', visibility='public')).json()
        signed = await self.signed_url(obj)
        renamed = await self.client.patch('/api/v1/objects/' + obj['id'], headers=self.headers(), json={'name': 'new.csv'})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        updated = renamed.json()
        self.assertEqual(updated['id'], obj['id'])
        self.assertEqual(updated['key'], 'docs/2026/new.csv')
        self.assertEqual(updated['content_type'], 'text/csv')
        for field in ['size', 'sha256', 'download_url', 'public_url', 'bucket_id', 'visibility']:
            self.assertEqual(updated[field], obj[field], field)
        self.assertEqual((await self.anon.get(signed)).status_code, 403)
        download = await self.client.get(f"/api/v1/objects/{obj['id']}/content", headers=self.headers())
        self.assertEqual(download.content, b'hello')
        self.assertIn('new.csv', download.headers['content-disposition'])
        self.assertEqual((await self.anon.get('/public/' + obj['id'])).content, b'hello')
        self.assertEqual(len(self.app.state.storage.files), 1)
        self.assertEqual(self.app.state.storage.deleted, [])
        moved = await self.client.patch('/api/v1/objects/' + obj['id'], headers=self.headers(), json={'name': 'root.txt', 'prefix': ''})
        self.assertEqual(moved.json()['key'], 'root.txt')
        signed = await self.signed_url(moved.json())
        noop = await self.client.patch('/api/v1/objects/' + obj['id'], headers=self.headers(), json={'name': 'root.txt'})
        self.assertEqual(noop.status_code, 200)
        self.assertEqual((await self.anon.get(signed)).status_code, 200)

    async def test_rename_conflicts_invalid_paths_and_ownership(self):
        first = (await self.api_upload(name='first.txt')).json()
        second = (await self.api_upload(name='second.txt')).json()
        response = await self.client.patch('/api/v1/objects/' + first['id'], headers=self.headers(), json={'name': 'second.txt'})
        self.assertEqual(response.status_code, 409)
        original = await StoredObject.get(id=first['id'])
        self.assertEqual(original.filename, 'first.txt')
        self.assertEqual(original.share_version, 0)
        for body in [{'name': ''}, {'name': '..'}, {'name': '../evil'}, {'name': 'bad\\name'}, {'name': 'line\nbreak'},
                     {'name': 'a'*256}, {'name': 'ok.txt', 'prefix': '../bad'}, {'name': 'ok.txt', 'prefix': 'a//b'}]:
            response = await self.client.patch('/api/v1/objects/' + first['id'], headers=self.headers(), json=body)
            self.assertEqual(response.status_code, 422, body)
        self.assertEqual((await self.client.patch('/api/v1/objects/' + first['id'], headers=self.headers(self.admin), json={'name': 'stolen.txt'})).status_code, 404)
        self.assertEqual((await self.client.delete('/api/v1/objects/' + second['id'], headers=self.headers(self.admin))).status_code, 404)
        self.assertEqual((await self.anon.delete('/api/v1/objects/' + second['id'])).status_code, 401)
        self.assertEqual(self.app.state.storage.deleted, [])

    async def test_delete_removes_remote_object_record_and_all_read_links(self):
        obj = (await self.api_upload(visibility='public')).json()
        signed = await self.signed_url(obj)
        response = await self.client.delete('/api/v1/objects/' + obj['id'], headers=self.headers())
        self.assertEqual(response.status_code, 204, response.text)
        self.assertFalse(await StoredObject.filter(id=obj['id']).exists())
        self.assertEqual(self.app.state.storage.deleted, [1])
        self.assertEqual(self.app.state.storage.files, {})
        self.assertEqual((await self.anon.get('/public/' + obj['id'])).status_code, 404)
        self.assertEqual((await self.anon.get(signed)).status_code, 403)
        self.assertEqual((await self.client.get('/api/v1/objects/' + obj['id'], headers=self.headers())).status_code, 404)
        self.assertEqual((await self.client.get('/api/v1/objects/' + obj['id'] + '/content', headers=self.headers())).status_code, 404)
        self.assertEqual((await self.client.delete('/api/v1/objects/' + obj['id'], headers=self.headers())).status_code, 404)
        self.assertEqual((await self.client.get('/api/v1/objects', headers=self.headers())).json(), [])

    async def test_partial_chunk_deletion_is_inaccessible_and_retryable(self):
        bucket = await self.api_bucket()
        manifest = MANIFEST_PREFIX + json.dumps([{'file_id': str(n), 'message_id': n, 'size': 5} for n in [101, 102, 103]])
        obj = await StoredObject.create(owner_id=self.alice.id, bucket_id=bucket, key='large.txt', filename='large.txt',
            size=15, content_type='text/plain', sha256=hashlib.sha256(b'x'*15).hexdigest(), backend='telegram',
            remote_id=manifest, remote_message_id=101, visibility='public', download_url='http://test/api/v1/objects/test/content')

        class PartialStorage:
            fail = True
            calls = []
            async def delete(self, message_id):
                self.calls.append(message_id)
                if message_id == 102 and self.fail:
                    raise StorageError('temporary failure')

        storage = PartialStorage()
        self.app.state.storages['telegram'] = storage
        signed = await self.signed_url({'id': str(obj.id)})
        response = await self.client.delete(f'/api/v1/objects/{obj.id}', headers=self.headers())
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.headers['x-deletion-state'], 'pending')
        await obj.refresh_from_db()
        self.assertTrue(obj.deleting)
        self.assertEqual(obj.visibility, 'private')
        self.assertEqual(obj.delete_message_ids, [102])
        self.assertEqual(storage.calls, [101, 102, 103])
        self.assertEqual((await self.anon.get('/public/' + str(obj.id))).status_code, 404)
        self.assertEqual((await self.anon.get(signed)).status_code, 403)
        for suffix in ['content', 'preview']:
            self.assertEqual((await self.client.get(f'/api/v1/objects/{obj.id}/{suffix}', headers=self.headers())).status_code, 404)
        self.assertEqual((await self.client.head(f'/api/v1/objects/{obj.id}/content', headers=self.headers())).status_code, 404)
        self.assertEqual((await self.client.patch(f'/api/v1/objects/{obj.id}', headers=self.headers(), json={'name':'other.txt'})).status_code, 409)
        self.assertEqual((await self.client.patch(f'/api/v1/objects/{obj.id}/visibility', headers=self.headers(), json={'visibility':'public'})).status_code, 409)
        self.assertEqual((await self.client.post(f'/api/v1/objects/{obj.id}/presign', headers=self.headers(), json={})).status_code, 409)
        self.assertEqual((await self.client.delete(f'/api/v1/buckets/{bucket}', headers=self.headers())).status_code, 409)
        await self.login('alice')
        page = await self.client.get('/files/' + str(obj.id))
        self.assertIn('حذف در انتظار تکمیل', page.text)
        self.assertNotIn('presign-form', page.text)
        self.assertEqual((await self.client.get(f'/files/{obj.id}/preview')).status_code, 404)
        storage.fail = False
        self.assertEqual((await self.client.delete(f'/api/v1/objects/{obj.id}', headers=self.headers())).status_code, 204)
        self.assertEqual(storage.calls, [101, 102, 103, 102])
        self.assertFalse(await StoredObject.filter(id=obj.id).exists())
        self.assertEqual((await self.client.delete('/api/v1/buckets/' + bucket, headers=self.headers())).status_code, 204)

    async def test_delete_uses_recorded_backend_and_missing_backend_preserves_object(self):
        obj = (await self.api_upload()).json()
        original = self.app.state.storages.pop('telegram')
        self.assertEqual((await self.client.delete('/api/v1/objects/' + obj['id'], headers=self.headers())).status_code, 503)
        record = await StoredObject.get(id=obj['id'])
        self.assertFalse(record.deleting)
        other = MemoryStorage()
        self.app.state.storage = other
        self.app.state.storages = {'bale': other, 'telegram': original}
        self.assertEqual((await self.client.delete('/api/v1/objects/' + obj['id'], headers=self.headers())).status_code, 204)
        self.assertEqual(original.deleted, [1])
        self.assertEqual(other.deleted, [])

    async def test_bucket_default_can_be_renamed_and_deleted_without_recreation(self):
        self.assertEqual((await self.client.get('/api/v1/buckets', headers=self.headers())).json(), [])
        obj = (await self.api_upload()).json()
        original_bucket = obj['bucket_id']
        self.assertEqual((await Bucket.get(id=original_bucket)).name, 'default')
        response = await self.client.patch('/api/v1/buckets/' + original_bucket, headers=self.headers(), json={'name':'my-files'})
        self.assertEqual(response.status_code, 200)
        implicit = (await self.api_upload(name='second.txt')).json()
        self.assertEqual(implicit['bucket_id'], original_bucket)
        await initialize_database(SimpleNamespace())
        self.assertEqual(await Bucket.filter(owner_id=self.alice.id).count(), 1)
        self.assertFalse(await Bucket.filter(owner_id=self.alice.id, name='default').exists())
        for file in [obj, implicit]:
            self.assertEqual((await self.client.delete('/api/v1/objects/' + file['id'], headers=self.headers())).status_code, 204)
        self.assertEqual((await self.client.delete('/api/v1/buckets/' + original_bucket, headers=self.headers())).status_code, 204)
        await self.login('alice')
        self.assertEqual((await self.client.get('/api/v1/buckets', headers=self.headers())).json(), [])
        self.assertIn('اولین باکت', (await self.client.get('/buckets')).text)
        await self.client.get('/')
        self.assertEqual((await self.client.get('/files')).status_code, 303)
        self.assertEqual((await self.client.get('/upload')).status_code, 303)
        await initialize_database(SimpleNamespace())
        self.assertEqual(await Bucket.filter(owner_id=self.alice.id).count(), 0)

    async def test_console_confirmation_csrf_rename_and_delete_routes(self):
        obj = (await self.api_upload(prefix='docs', name='hello.txt')).json()
        await self.login('alice')
        csrf = self.client.cookies['console_csrf']
        rename_url = '/files/' + obj['id'] + '/rename'
        self.assertEqual((await self.client.get(rename_url)).status_code, 200)
        self.assertEqual((await self.client.post(rename_url, data={'csrf':'wrong', 'name':'bad.txt'})).status_code, 403)
        result = await self.client.post(rename_url, data={'csrf':csrf, 'name':'new.txt', 'prefix':''})
        self.assertEqual(result.status_code, 303)
        self.assertEqual((await StoredObject.get(id=obj['id'])).key, 'new.txt')
        delete_url = '/files/' + obj['id'] + '/delete'
        confirmation = await self.client.get(delete_url)
        self.assertEqual(confirmation.status_code, 200)
        self.assertIn('حذف شود', confirmation.text)
        self.assertTrue(await StoredObject.filter(id=obj['id']).exists())
        self.assertEqual(self.app.state.storage.deleted, [])
        self.assertEqual((await self.client.post(delete_url, data={'csrf':csrf})).status_code, 422)
        self.assertEqual((await self.client.post(delete_url, data={'csrf':'wrong','confirm':'delete'})).status_code, 403)
        result = await self.client.post(delete_url, data={'csrf':csrf,'confirm':'delete'})
        self.assertEqual(result.status_code, 303)
        self.assertIn('/buckets/' + obj['bucket_id'], result.headers['location'])
        self.assertFalse(await StoredObject.filter(id=obj['id']).exists())
        bucket = obj['bucket_id']
        self.assertEqual((await self.client.get(f'/buckets/{bucket}/settings')).status_code, 200)
        self.assertEqual((await self.client.get(f'/buckets/{bucket}/delete')).status_code, 200)
        self.assertTrue(await Bucket.filter(id=bucket).exists())
        response = await self.client.post(f'/buckets/{bucket}/delete', data={'csrf':csrf,'confirm':'delete'})
        self.assertEqual(response.status_code, 303)
        self.assertFalse(await Bucket.filter(id=bucket).exists())

    async def test_chunk_manifest_validation_and_deduplication(self):
        self.assertEqual(object_message_ids('single', 8), [8])
        self.assertEqual(object_message_ids(MANIFEST_PREFIX + '[{"message_id":8},{"message_id":8},{"message_id":9}]', 8), [8, 9])
        for value in ['[]', '{}', 'invalid', '[{"message_id":true}]', '[{"message_id":-1}]', '[{}]']:
            with self.assertRaises(StorageError):
                object_message_ids(MANIFEST_PREFIX + value, 1)

    async def test_remote_delete_already_missing_is_idempotent_but_other_errors_fail(self):
        class FakeResponse:
            status = 400
            description = 'Bad Request: message to delete not found'
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return False
            async def json(self): return {'ok':False, 'description':self.description}
        class FakeSession:
            response = FakeResponse()
            def post(self, *args, **kwargs): return self.response
        class TestStorage(BotAPIStorage):
            name = 'test'
            origin = 'https://storage.invalid'
        session = FakeSession()
        storage = TestStorage(session, 'unused', 'demo')
        await storage.delete(8)
        session.response.description = 'Bad Request: message cannot be deleted'
        with self.assertRaises(StorageError):
            await storage.delete(8)

    async def test_delete_uses_original_chat_and_never_guesses_legacy_destination(self):
        obj = (await self.api_upload()).json()

        class FakeResponse:
            status = 200
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return False
            async def json(self): return {'ok':True, 'result':True}
        class FakeSession:
            def __init__(self): self.calls = []
            def post(self, url, data, **kwargs):
                self.calls.append(data)
                return FakeResponse()
        class TestStorage(BotAPIStorage):
            name = 'telegram'
            origin = 'https://storage.invalid'
        session = FakeSession()
        backend = TestStorage(session, 'unused', '-100999')
        self.app.state.storages['telegram'] = backend
        response = await self.client.delete('/api/v1/objects/' + obj['id'], headers=self.headers())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.headers['x-deletion-state'], 'destination-required')
        self.assertEqual(session.calls, [])
        self.assertFalse((await StoredObject.get(id=obj['id'])).deleting)
        self.app.state.settings.legacy_delete_telegram_chat_id = '-100111'
        response = await self.client.delete('/api/v1/objects/' + obj['id'], headers=self.headers())
        self.assertEqual(response.status_code, 204)
        self.assertEqual(session.calls, [{'chat_id':'-100111', 'message_id':1}])
        next_obj = (await self.api_upload(name='another.txt')).json()
        await StoredObject.filter(id=next_obj['id']).update(remote_chat_id='-100222')
        self.assertEqual((await self.client.delete('/api/v1/objects/' + next_obj['id'], headers=self.headers())).status_code, 204)
        self.assertEqual(session.calls[-1], {'chat_id':'-100222', 'message_id':2})

    async def test_remote_upload_records_numeric_chat_for_single_and_chunked_objects(self):
        class TestStorage(BotAPIStorage):
            name = 'telegram'
            origin = 'https://storage.invalid'
        storage = TestStorage(None, 'unused', '@mutable-channel-name')
        storage._call = AsyncMock(return_value={'document': {'file_id': 'file-one'}, 'message_id':9, 'chat': {'id':-100123}})
        uploaded = await storage._upload_one(BytesIO(b'hello'), 'a.txt', 'application/octet-stream')
        self.assertEqual(uploaded.chat_id, '-100123')
        storage.chunk_bytes = 3
        storage._upload_one = AsyncMock(side_effect=[RemoteObject('one', 1, chat_id='-100123'), RemoteObject('two', 2, chat_id='-100123')])
        with patch('app.storage.bot_api.asyncio.sleep', new=AsyncMock()):
            chunked = await storage.upload(BytesIO(b'abcdef'), 'a.txt', 'application/octet-stream')
        self.assertEqual(chunked.chat_id, '-100123')
        self.assertEqual(object_message_ids(chunked.file_id, chunked.message_id), [1, 2])
        self.app.state.storage.upload = AsyncMock(return_value=chunked)
        obj = (await self.api_upload()).json()
        self.assertEqual((await StoredObject.get(id=obj['id'])).remote_chat_id, '-100123')
