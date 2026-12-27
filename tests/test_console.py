import re
import unittest
from types import SimpleNamespace
from uuid import uuid4

import httpx
from pydantic import SecretStr
from tortoise import Tortoise

from app.application import create_app
from app.browsing import browse_bucket
from app.database import initialize_database
from app.models import Bucket, StoredObject, User
from app.security import create_access_token, hash_password
from app.storage.base import RemoteObject


class MemoryStorage:
    def __init__(self):
        self.files = {}
        self.deleted = []
        self.message_keys = {}
        self.next_message_id = 0

    async def upload(self, file, filename, content_type):
        key = str(uuid4())
        self.files[key] = file.read()
        self.next_message_id += 1
        self.message_keys[self.next_message_id] = key
        return RemoteObject(key, self.next_message_id)

    async def download(self, remote_id, target, limit):
        target.write(self.files[remote_id])
        target.seek(0)

    async def delete(self, message_id):
        self.deleted.append(message_id)
        key = self.message_keys.pop(message_id, None)
        self.files.pop(key, None)


class ConsoleCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await Tortoise.init(db_url='sqlite://:memory:', modules={'models': ['app.models']})
        await Tortoise.generate_schemas()
        self.app = create_app()
        self.app.state.settings = SimpleNamespace(
            jwt_secret_key=SecretStr('test-secret-' * 8), access_token_expire_minutes=60,
            public_base_url='http://test', storage_backend='telegram', max_file_bytes=1000)
        self.app.state.storage = MemoryStorage()
        self.app.state.storages = {'telegram': self.app.state.storage}
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test')
        self.anon = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test')
        encoded = await hash_password('test-password-123')
        self.admin = await User.create(username='admin', password_hash=encoded, status='approved', is_admin=True)
        self.alice = await User.create(username='alice', password_hash=encoded, status='approved')

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.anon.aclose()
        await Tortoise.close_connections()

    def headers(self, user=None):
        return {'Authorization': 'Bearer ' + create_access_token(user or self.alice, self.app.state.settings)}

    async def login(self, username):
        await self.client.get('/login')
        response = await self.client.post('/login', data={
            'username': username, 'password': 'test-password-123',
            'csrf': self.client.cookies['console_csrf']})
        self.assertEqual(response.status_code, 303)

    async def api_bucket(self, name='project-one', user=None):
        response = await self.client.post('/api/v1/buckets', headers=self.headers(user), json={'name': name})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()['id']

    async def api_upload(self, bucket=None, prefix='', name='hello.txt', data=b'hello', visibility='private', user=None):
        fields = {'prefix': prefix, 'visibility': visibility}
        if bucket:
            fields['bucket_id'] = bucket
        return await self.client.post('/api/v1/objects', headers=self.headers(user), data=fields, files={'file': (name, data)})



class ConsoleTest(ConsoleCase):
    async def test_pages_are_separate_and_admin_access_is_enforced(self):
        self.assertEqual((await self.client.get('/')).status_code, 303)
        await self.login('alice')
        await self.api_bucket()
        for path, marker in [('/', 'جریان آپلودها'), ('/buckets', 'ساخت باکت'), ('/files', 'این پوشه هنوز'),
                             ('/upload', 'name="file"'), ('/analytics', 'آخرین آپلودهای شما')]:
            page = await self.client.get(path)
            self.assertEqual(page.status_code, 200, path)
            self.assertIn(marker, page.text)
            self.assertEqual(page.text.count('aria-current="page"'), 1)
            navigation = re.search(r'<nav class="main-nav"[^>]*>(.*?)</nav>', page.text, re.S).group(1)
            self.assertNotIn('href="#', navigation)
            if path != '/upload':
                self.assertNotIn('type="file"', page.text)
            if path != '/files':
                self.assertNotIn('browser-panel', page.text)
        self.assertEqual((await self.client.get('/admin/users')).status_code, 403)
        self.assertEqual((await self.client.get('/api/v1/objects')).status_code, 401)
        self.assertEqual((await self.client.post('/admin/users/' + str(self.admin.id) + '/status', data={
            'csrf': self.client.cookies['console_csrf'], 'status': 'suspended'})).status_code, 403)
        pending = await User.create(username='newuser', password_hash='unused')
        await self.login('admin')
        page = await self.client.get('/admin/users?status=pending')
        self.assertEqual(page.status_code, 200)
        self.assertIn('newuser', page.text)
        response = await self.client.post(f'/admin/users/{pending.id}/status', data={
            'csrf': self.client.cookies['console_csrf'], 'status': 'approved'})
        self.assertEqual(response.headers['location'], '/admin/users')
        await pending.refresh_from_db()
        self.assertEqual(pending.status, 'approved')
        await self.client.post('/logout', data={'csrf': self.client.cookies['console_csrf']})
        self.assertEqual((await self.client.get('/')).status_code, 303)

    async def test_console_upload_folder_browse_download_and_search(self):
        await self.login('alice')
        csrf = self.client.cookies['console_csrf']
        self.assertEqual((await self.client.post('/upload', data={'csrf': 'wrong'}, files={'file': ('hello.txt', b'hello')})).status_code, 403)
        result = await self.client.post('/upload', data={'csrf': csrf, 'prefix': 'docs/2026'}, files={'file': ('hello.txt', b'hello')})
        self.assertEqual(result.status_code, 303)
        obj = await StoredObject.first()
        self.assertEqual(obj.visibility, 'private')
        root = await self.client.get('/files')
        self.assertIn('folder-row', root.text)
        self.assertNotIn('hello.txt', root.text)
        docs = await self.client.get(f'/buckets/{obj.bucket_id}?prefix=docs/')
        self.assertIn('2026', docs.text)
        self.assertNotIn('hello.txt', docs.text)
        leaf = await self.client.get(result.headers['location'])
        self.assertIn('hello.txt', leaf.text)
        self.assertIn('پوشه بالاتر', leaf.text)
        self.assertEqual((await self.client.get(f'/files/{obj.id}/download')).content, b'hello')
        detail = await self.client.get(f'/files/{obj.id}')
        self.assertEqual(detail.status_code, 200)
        self.assertIn('SHA-256', detail.text)
        self.assertNotIn('readonly', detail.text)
        self.assertIn('hello.txt', (await self.client.get('/files?q=hello')).text)
        self.assertIn('فایلی با این نام پیدا نشد', (await self.client.get('/files?q=missing')).text)
        self.assertEqual((await self.client.get('/files?prefix=../')).status_code, 422)
        page = await self.client.get('/')
        self.assertEqual(len(re.findall('class="chart-bar"', page.text)), 7)
        self.assertIn('height="138.0"', page.text)
        self.assertEqual((await self.client.get('/static/console.css')).status_code, 200)
        await self.login('admin')
        self.assertEqual((await self.client.get(f'/files/{obj.id}/download')).status_code, 404)
        self.assertEqual((await self.client.get(f'/buckets/{obj.bucket_id}')).status_code, 404)
        self.assertIn('alice', (await self.client.get('/analytics')).text)

    async def test_bucket_crud_uniqueness_and_ownership(self):
        first = await self.api_bucket()
        second = await self.api_bucket('project-two')
        for bucket in [first, second]:
            self.assertEqual((await self.api_upload(bucket)).status_code, 201)
        self.assertEqual((await self.api_upload(first)).status_code, 409)
        duplicate = await self.client.post('/api/v1/buckets', headers=self.headers(), json={'name': 'project-one'})
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual((await self.client.delete('/api/v1/buckets/' + first, headers=self.headers())).status_code, 409)
        renamed = await self.client.patch('/api/v1/buckets/' + first, headers=self.headers(), json={'name': 'renamed'})
        self.assertEqual(renamed.json()['name'], 'renamed')
        for name in ['ABCD', '../bad', 'ab', '-bad', 'bad-', 'bad/name']:
            result = await self.client.post('/api/v1/buckets', headers=self.headers(), json={'name': name})
            self.assertEqual(result.status_code, 422, name)
        for method in ['get', 'delete']:
            response = await getattr(self.client, method)('/api/v1/buckets/' + first, headers=self.headers(self.admin))
            self.assertEqual(response.status_code, 404)
        self.assertEqual((await self.api_upload(first, user=self.admin)).status_code, 404)
        result = await self.client.get('/api/v1/objects?bucket_id=' + first, headers=self.headers(self.admin))
        self.assertEqual(result.status_code, 404)
        other = await self.api_bucket('renamed', self.admin)
        self.assertNotEqual(other, first)
        empty = await self.api_bucket('empty-bucket')
        self.assertEqual((await self.client.delete('/api/v1/buckets/' + empty, headers=self.headers())).status_code, 204)
        default_id = await self.api_bucket('default')
        self.assertEqual((await self.client.patch('/api/v1/buckets/' + default_id, headers=self.headers(), json={'name': 'changed'})).status_code, 200)
        self.assertEqual((await self.client.delete('/api/v1/buckets/' + default_id, headers=self.headers())).status_code, 204)
        response = await self.client.get('/api/v1/objects?bucket_id=' + second, headers=self.headers())
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]['bucket_id'], second)

    async def test_public_links_and_switching_back_to_private(self):
        result = await self.api_upload()
        self.assertEqual(result.status_code, 201, result.text)
        obj = result.json()
        self.assertIsNone(obj['public_url'])
        public_path = '/public/' + obj['id']
        self.assertEqual((await self.anon.get(public_path)).status_code, 404)
        self.assertIn('no-store', (await self.anon.get(public_path)).headers['cache-control'])
        result = await self.client.patch('/api/v1/objects/' + obj['id'] + '/visibility',
                                         headers=self.headers(), json={'visibility': 'public'})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['public_url'], 'http://test' + public_path)
        response = await self.anon.get(public_path)
        self.assertEqual(response.content, b'hello')
        self.assertIn('no-store', response.headers['cache-control'])
        self.assertIn('attachment', response.headers['content-disposition'])
        self.assertEqual((await self.anon.get('/api/v1/objects/' + obj['id'])).status_code, 401)
        result = await self.client.patch('/api/v1/objects/' + obj['id'] + '/visibility',
                                         headers=self.headers(self.admin), json={'visibility': 'private'})
        self.assertEqual(result.status_code, 404)
        await User.filter(id=self.alice.id).update(status='suspended')
        self.assertEqual((await self.anon.get(public_path)).status_code, 404)
        await User.filter(id=self.alice.id).update(status='approved')
        await self.login('alice')
        detail = await self.client.get('/files/' + obj['id'])
        self.assertIn('http://test' + public_path, detail.text)
        response = await self.client.post('/files/' + obj['id'] + '/visibility', data={
            'csrf': self.client.cookies['console_csrf'], 'visibility': 'private'})
        self.assertEqual(response.status_code, 303)
        self.assertEqual((await self.anon.get(public_path)).status_code, 404)
        self.assertEqual((await self.client.get('/files/' + obj['id'] + '/download')).content, b'hello')
        direct_public = await self.api_upload(name='public.txt', visibility='public', data=b'world')
        self.assertEqual((await self.anon.get('/public/' + direct_public.json()['id'])).content, b'world')
        self.assertEqual((await self.api_upload(name='bad.txt', visibility='invalid')).status_code, 422)

    async def test_deleted_bucket_during_remote_upload_cleans_up_remote_object(self):
        bucket_id = await self.api_bucket()
        upload = self.app.state.storage.upload

        async def delete_while_uploading(file, filename, content_type):
            remote = await upload(file, filename, content_type)
            await Bucket.filter(id=bucket_id).delete()
            return remote

        self.app.state.storage.upload = delete_while_uploading
        response = await self.api_upload(bucket_id)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(await StoredObject.all().count(), 0)
        self.assertEqual(self.app.state.storage.deleted, [1])

    async def test_virtual_folders_grouping_pagination_and_prefix_boundaries(self):
        bucket_id = await self.api_bucket()
        for prefix, name in [('docs/2026', 'one.txt'), ('docs/2026', 'two.txt'), ('docs-old', 'three.txt'),
                             ('docs', 'four.txt'), ('', 'root.txt'), ('a_b', 'under.txt'), ('axb', 'other.txt')]:
            self.assertEqual((await self.api_upload(bucket_id, prefix, name)).status_code, 201)
        bucket = await Bucket.get(id=bucket_id)
        root = await browse_bucket(bucket, self.alice)
        self.assertEqual([entry['folder']['name'] for entry in root['entries'] if entry['kind'] == 'folder'], ['a_b', 'axb', 'docs', 'docs-old'])
        child = await browse_bucket(bucket, self.alice, 'docs')
        self.assertEqual(child['total_files'], 3)
        self.assertEqual(child['entries'][0]['folder']['files'], 2)
        self.assertEqual(child['entries'][0]['folder']['size'], 10)
        self.assertEqual(child['entries'][1]['file'].filename, 'four.txt')
        searched = await browse_bucket(bucket, self.alice, 'docs/', 'two')
        self.assertEqual(searched['total_entries'], 1)
        self.assertEqual(searched['entries'][0]['file'].filename, 'two.txt')
        literal = await browse_bucket(bucket, self.alice, 'a_b')
        self.assertEqual(literal['total_files'], 1)
        self.assertEqual(literal['entries'][0]['file'].filename, 'under.txt')
        page = await browse_bucket(bucket, self.alice, page=2, page_size=2)
        self.assertEqual(page['total_entries'], 5)
        self.assertEqual(len(page['entries']), 2)
        self.assertEqual(page['entries'][0]['folder']['name'], 'docs')
        leaf = await browse_bucket(bucket, self.alice, 'docs/2026')
        self.assertEqual(leaf['parent_prefix'], 'docs/')
        self.assertEqual([crumb['name'] for crumb in leaf['crumbs']], ['docs', '2026'])
        response = await self.client.get('/api/v1/buckets/' + bucket_id + '/browse?prefix=docs/', headers=self.headers())
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['folders'][0]['name'], '2026')
        self.assertEqual(data['files'][0]['filename'], 'four.txt')
        self.assertNotIn('remote_id', data['files'][0])
        self.assertEqual((await self.anon.get('/api/v1/buckets/' + bucket_id + '/browse')).status_code, 401)
        self.assertEqual((await self.client.get('/api/v1/buckets/' + bucket_id + '/browse', headers=self.headers(self.admin))).status_code, 404)

    async def test_unicode_prefix_links_and_html_escaping(self):
        from html import unescape
        await self.login('alice')
        obj = (await self.api_upload(prefix='مالی & 2026', name='<note>.txt')).json()
        root = await self.client.get('/files')
        links = re.findall(r'href="([^\"]+)"', root.text)
        folder_link = next(unescape(link) for link in links if 'prefix=' in link and '%26' in link)
        leaf = await self.client.get(folder_link)
        self.assertEqual(leaf.status_code, 200)
        self.assertIn('&lt;note&gt;.txt', leaf.text)
        self.assertNotIn('<note>', leaf.text)
        detail = await self.client.get('/files/' + obj['id'])
        self.assertEqual(detail.status_code, 200)
        self.assertIn('&lt;note&gt;.txt', detail.text)

    async def test_existing_objects_migrate_idempotently_to_private_default_bucket(self):
        legacy = await StoredObject.create(owner_id=self.alice.id, key='archive/old.txt', filename='old.txt',
            content_type='text/plain', size=3, sha256='a'*64, remote_id='legacy', remote_message_id=1,
            download_url='http://test/api/v1/objects/legacy/content')
        original_id = legacy.id
        for _ in range(2):
            await initialize_database(SimpleNamespace())
        await legacy.refresh_from_db()
        self.assertEqual(legacy.id, original_id)
        self.assertEqual(legacy.visibility, 'private')
        self.assertEqual(legacy.key, 'archive/old.txt')
        self.assertEqual(legacy.download_url, 'http://test/api/v1/objects/legacy/content')
        self.assertEqual((await Bucket.get(id=legacy.bucket_id)).name, 'default')
        self.assertEqual(await Bucket.filter(owner_id=self.alice.id, name='default').count(), 1)

    async def test_registration_and_console_bucket_management(self):
        await self.client.get('/register')
        response = await self.client.post('/register', data={
            'csrf': self.client.cookies['console_csrf'], 'username': 'newuser', 'password': 'new-password-123'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((await User.get(username='newuser')).status, 'pending')
        await self.login('alice')
        csrf = self.client.cookies['console_csrf']
        result = await self.client.post('/buckets', data={'csrf': csrf, 'name': 'new-project'})
        self.assertEqual(result.status_code, 303)
        page = await self.client.get(result.headers['location'])
        self.assertEqual(page.status_code, 200)
        self.assertIn('تنظیمات باکت', page.text)
        bucket = await Bucket.get(name='new-project')
        response = await self.client.post(f'/buckets/{bucket.id}/rename', data={'csrf': csrf, 'name': 'renamed'})
        self.assertEqual(response.status_code, 303)
        self.assertIn('renamed', (await self.client.get('/buckets')).text)
        response = await self.client.post(f'/buckets/{bucket.id}/delete', data={'csrf': csrf, 'confirm': 'delete'})
        self.assertEqual(response.headers['location'].split('?')[0], '/buckets')
        self.assertFalse(await Bucket.filter(id=bucket.id).exists())


if __name__ == '__main__':
    unittest.main()
