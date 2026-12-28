from unittest.mock import AsyncMock, patch

import jwt
from pydantic import SecretStr

from test_console import ConsoleCase
from test_office import package
from app.onlyoffice import internal_download_url


class OnlyOfficeTest(ConsoleCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.app.state.settings.onlyoffice_public_url = 'https://office.example.test'
        self.app.state.settings.onlyoffice_internal_url = 'http://office:80'
        self.app.state.settings.onlyoffice_app_url = 'http://app:8000'
        self.app.state.settings.onlyoffice_jwt_secret = SecretStr('office-secret-' * 4)

    async def test_signed_editor_transfer_and_copy_callback(self):
        policy = (await self.client.get('/')).headers['content-security-policy']
        self.assertIn("script-src 'self' https://office.example.test", policy)
        self.assertIn("frame-src 'self' blob: https://office.example.test", policy)
        original = package('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Before</w:t></w:r></w:p></w:body></w:document>')
        obj = (await self.api_upload(name='notes.docx', data=original)).json()
        result = await self.client.get(f"/api/v1/objects/{obj['id']}/office-editor", headers=self.headers())
        self.assertEqual(result.status_code, 200, result.text)
        config = result.json()['config']
        self.assertEqual(config['documentType'], 'word')
        self.assertEqual(result.json()['api_url'], 'https://office.example.test/web-apps/apps/api/documents/api.js')
        self.assertEqual(jwt.decode(config['token'], self.app.state.settings.onlyoffice_jwt_secret.get_secret_value(), algorithms=['HS256'], options={'verify_aud': False})['document'], config['document'])
        transfer = config['document']['url'].replace('http://app:8000', '')
        response = await self.client.get(transfer)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.content, original)
        self.assertEqual((await self.client.get(transfer.replace('token=', 'token=x'))).status_code, 403)
        self.assertEqual((await self.client.get(f"/api/v1/objects/{obj['id']}/office-editor", headers=self.headers(self.admin))).status_code, 404)

        callback = config['editorConfig']['callbackUrl'].replace('http://app:8000', '')
        body = {'status': 2, 'key': config['document']['key'], 'url': 'https://office.example.test/cache/saved.docx'}
        body['token'] = jwt.encode(body, self.app.state.settings.onlyoffice_jwt_secret.get_secret_value(), algorithm='HS256')
        with patch('app.api.objects.download_saved', new=AsyncMock(return_value=original)) as download:
            saved = await self.client.post(callback, json=body)
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json(), {'error': 0})
            self.assertEqual((await self.client.post(callback, json=body)).status_code, 200)
            download.assert_awaited_once()
        files = (await self.client.get('/api/v1/objects', headers=self.headers())).json()
        self.assertEqual(len(files), 2)
        self.assertEqual(files[1]['visibility'], 'private')
        self.assertEqual((await self.client.get(f"/api/v1/objects/{obj['id']}/content", headers=self.headers())).content, original)

    async def test_callback_rejects_bad_signature_key_and_download_host(self):
        original = package('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Before</w:t></w:r></w:p></w:body></w:document>')
        obj = (await self.api_upload(name='notes.docx', data=original)).json()
        config = (await self.client.get(f"/api/v1/objects/{obj['id']}/office-editor", headers=self.headers())).json()['config']
        callback = config['editorConfig']['callbackUrl'].replace('http://app:8000', '')
        self.assertEqual((await self.client.post(callback, json={'status': 2, 'key': config['document']['key'], 'url': 'http://evil.test/file'})).status_code, 403)
        wrong = {'status': 2, 'key': 'wrong', 'url': 'http://office:80/cache/file'}
        wrong['token'] = jwt.encode(wrong, self.app.state.settings.onlyoffice_jwt_secret.get_secret_value(), algorithm='HS256')
        self.assertEqual((await self.client.post(callback, json=wrong)).status_code, 403)
        self.assertEqual(internal_download_url(self.app.state.settings, 'https://office.example.test/cache/file'), 'http://office:80/cache/file')
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            internal_download_url(self.app.state.settings, 'http://127.0.0.1/admin')
