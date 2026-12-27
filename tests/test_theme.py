from test_console import ConsoleCase


class ThemeTest(ConsoleCase):
    async def test_theme_persists_across_login_and_panel_pages(self):
        page = await self.client.get('/login')
        self.assertIn('data-theme="system"', page.text)
        self.assertIn("script-src 'none'", page.headers['content-security-policy'])
        response = await self.client.post('/preferences/theme', data={
            'csrf': self.client.cookies['console_csrf'], 'theme':'dark', 'next':'/register'})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers['location'], '/register')
        cookie = response.headers['set-cookie']
        self.assertIn('console_theme=dark', cookie)
        self.assertIn('Max-Age=31536000', cookie)
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=lax', cookie)
        self.assertIn('data-theme="dark"', (await self.client.get('/register')).text)
        await self.login('alice')
        self.assertIn('data-theme="dark"', (await self.client.get('/')).text)
        response = await self.client.post('/preferences/theme', data={
            'csrf': self.client.cookies['console_csrf'], 'theme':'light', 'next':'/analytics'})
        self.assertEqual(response.headers['location'], '/analytics')
        self.assertIn('data-theme="light"', (await self.client.get('/analytics')).text)

    async def test_theme_validation_csrf_and_redirect_safety(self):
        await self.client.get('/login')
        csrf = self.client.cookies['console_csrf']
        self.assertEqual((await self.client.post('/preferences/theme', data={'theme':'dark','csrf':'wrong'})).status_code, 403)
        self.assertEqual((await self.client.post('/preferences/theme', data={'theme':'invalid','csrf':csrf})).status_code, 422)
        for target in ['https://outside.invalid', '//outside.invalid', '/\\outside.invalid', '/%2foutside.invalid',
                       '/%5coutside.invalid', '//[', '/\r\nInjected: value']:
            response = await self.client.post('/preferences/theme', data={'theme':'system', 'csrf':csrf, 'next':target})
            self.assertEqual(response.status_code, 303, target)
            self.assertEqual(response.headers['location'], '/', target)
        target = '/files?prefix=docs%2F2026%2F&q=report&page=2'
        response = await self.client.post('/preferences/theme', data={'theme':'dark','csrf':csrf,'next':target})
        self.assertEqual(response.headers['location'], target)

    async def test_shared_previews_offer_theme_without_an_account(self):
        obj = (await self.api_upload(name='hello.txt', visibility='public')).json()
        url = f"/public/{obj['id']}/preview"
        page = await self.anon.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertIn('انتخاب تم', page.text)
        response = await self.anon.post('/preferences/theme', data={
            'csrf':self.anon.cookies['console_csrf'], 'theme':'dark', 'next':url})
        self.assertEqual(response.headers['location'], url)
        self.assertIn('data-theme="dark"', (await self.anon.get(url)).text)
