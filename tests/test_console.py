import re
import unittest
from types import SimpleNamespace

import httpx
from pydantic import SecretStr
from tortoise import Tortoise

from app.application import create_app
from app.models import User
from app.security import hash_password
from app.storage.base import RemoteObject


class MemoryStorage:
    async def upload(self, file, filename, content_type):
        self.data = file.read()
        return RemoteObject('test-file', 1)

    async def download(self, remote_id, target, limit):
        target.write(self.data)
        target.seek(0)


class ConsoleTest(unittest.IsolatedAsyncioTestCase):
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
        encoded = await hash_password('test-password-123')
        self.admin = await User.create(username='admin', password_hash=encoded, status='approved', is_admin=True)
        self.alice = await User.create(username='alice', password_hash=encoded, status='approved')

    async def asyncTearDown(self):
        await self.client.aclose()
        await Tortoise.close_connections()

    async def login(self, username):
        await self.client.get('/login')
        response = await self.client.post('/login', data={
            'username': username, 'password': 'test-password-123',
            'csrf': self.client.cookies['console_csrf']})
        self.assertEqual(response.status_code, 303)

    async def test_user_upload_isolation_admin_stats_and_approval(self):
        self.assertEqual((await self.client.get('/')).status_code, 303)
        await self.login('alice')
        csrf = self.client.cookies['console_csrf']
        self.assertEqual((await self.client.post('/upload', data={'csrf': 'wrong'}, files={'file': ('hello.txt', b'hello')})).status_code, 403)
        result = await self.client.post('/upload', data={'csrf': csrf, 'prefix': 'docs'}, files={'file': ('hello.txt', b'hello')})
        self.assertEqual(result.status_code, 303)
        page = await self.client.get('/')
        self.assertEqual(page.status_code, 200)
        self.assertIn('hello.txt', page.text)
        self.assertIn('جریان آپلودها', page.text)
        self.assertEqual(len(re.findall('class="chart-bar"', page.text)), 7)
        self.assertIn('height="138.0"', page.text)
        self.assertNotIn('مدیریت کاربران', page.text)
        link = re.search(r'href="(/files/[^\"]+/download)"', page.text).group(1)
        self.assertEqual((await self.client.get(link)).content, b'hello')
        self.assertEqual((await self.client.get('/api/v1/objects')).status_code, 401)
        self.assertEqual((await self.client.post(f'/users/{self.admin.id}/status', data={'csrf': csrf, 'status': 'suspended'})).status_code, 403)
        pending = await User.create(username='newuser', password_hash='unused')
        await self.login('admin')
        self.assertEqual((await self.client.get(link)).status_code, 404)
        page = await self.client.get('/')
        self.assertEqual(page.status_code, 200)
        self.assertIn('مدیریت کاربران', page.text)
        self.assertIn('alice', page.text)
        self.assertIn('5.0 B', page.text)
        response = await self.client.post(f'/users/{pending.id}/status', data={
            'csrf': self.client.cookies['console_csrf'], 'status': 'approved'})
        self.assertEqual(response.status_code, 303)
        await pending.refresh_from_db()
        self.assertEqual(pending.status, 'approved')
        await self.client.post('/logout', data={'csrf': self.client.cookies['console_csrf']})
        self.assertEqual((await self.client.get('/')).status_code, 303)

    async def test_registration_search_and_empty_states(self):
        await self.client.get('/register')
        response = await self.client.post('/register', data={
            'csrf': self.client.cookies['console_csrf'], 'username': 'newuser', 'password': 'new-password-123'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((await User.get(username='newuser')).status, 'pending')
        await self.login('alice')
        response = await self.client.get('/?q=missing')
        self.assertEqual(response.status_code, 200)
        self.assertIn('فایلی با این نام پیدا نشد', response.text)
        self.assertEqual((await self.client.get('/static/console.css')).status_code, 200)


if __name__ == '__main__':
    unittest.main()
