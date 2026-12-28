from test_console import ConsoleCase


class SPAHostingTest(ConsoleCase):
    async def test_client_routes_serve_react_and_assets_have_no_html_fallback(self):
        for path in ['/', '/login', '/register', '/drive', '/recent', '/trash', '/analytics', '/admin/users']:
            response = await self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn('id="root"', response.text)
            self.assertIn('/assets/', response.text)
            self.assertIn("script-src 'self'", response.headers['content-security-policy'])
            self.assertNotIn('unsafe-inline', response.headers['content-security-policy'])
        self.assertEqual((await self.client.get('/api/v1/missing')).status_code, 404)
        self.assertEqual((await self.client.get('/assets/missing.js')).status_code, 404)
        self.assertEqual((await self.client.get('/static/missing.woff2')).status_code, 404)
        script = await self.client.get('/theme-init.js')
        self.assertEqual(script.status_code, 200)
        self.assertIn('telehost.theme', script.text)
        self.assertIn('system', script.text)

    async def test_session_cookie_and_csrf_protect_mutations(self):
        boot = await self.client.get('/api/v1/console/bootstrap')
        self.assertIsNone(boot.json()['user'])
        self.assertEqual((await self.client.post('/api/v1/console/session', json={'username':'alice','password':'test-password-123'})).status_code, 403)
        await self.login('alice')
        self.assertIn('console_session', self.client.cookies)
        self.assertEqual((await self.client.get('/api/v1/auth/me')).json()['username'],'alice')
        self.assertEqual((await self.client.get('/api/v1/console/bootstrap')).json()['user']['username'],'alice')
        self.assertEqual((await self.client.post('/api/v1/buckets', headers={'X-CSRF-Token':'bad'}, json={'name':'blocked'})).status_code, 403)
        self.assertEqual((await self.client.post('/api/v1/buckets', json={'name':'allowed'})).status_code, 201)
        self.assertEqual((await self.client.delete('/api/v1/console/session')).status_code, 204)
        self.assertNotIn('console_session', self.client.cookies)
        self.assertEqual((await self.client.get('/api/v1/objects')).status_code, 401)
