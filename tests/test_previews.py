from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import jwt

from test_console import ConsoleCase
from app.file_types import TEXT_PREVIEW_BYTES
from app.models import StoredObject, User


class PreviewTest(ConsoleCase):
    async def presign(self, obj, mode='download', expires_in=3600, user=None):
        return await self.client.post(f"/api/v1/objects/{obj['id']}/presign", headers=self.headers(user),
                                      json={'expires_in': expires_in, 'mode': mode})

    async def test_owner_preview_text_is_escaped_and_bounded(self):
        self.app.state.settings.max_file_bytes = TEXT_PREVIEW_BYTES * 2
        payload = b'<script>alert("unsafe")</script>\n' + b'x' * TEXT_PREVIEW_BYTES
        obj = (await self.api_upload(name='notes.html', data=payload)).json()
        self.assertEqual(obj['content_type'], 'text/html')
        await self.login('alice')
        page = await self.client.get(f"/api/v1/console/objects/{obj['id']}/preview")
        self.assertEqual(page.status_code, 200)
        self.assertIn('<script>', page.json()['text'])
        self.assertTrue(page.json()['truncated'])
        raw = await self.client.get(f"/api/v1/objects/{obj['id']}/preview")
        self.assertTrue(raw.headers['content-type'].startswith('text/plain'))
        self.assertIn('sandbox', raw.headers['content-security-policy'])
        self.assertEqual(raw.headers['x-content-type-options'], 'nosniff')
        self.assertEqual(raw.content, payload)
        self.assertEqual((await self.anon.get(f"/api/v1/console/objects/{obj['id']}/preview")).status_code, 401)
        self.assertEqual((await self.anon.get(f"/api/v1/objects/{obj['id']}/preview")).status_code, 401)
        await self.login('admin')
        self.assertEqual((await self.client.get(f"/api/v1/console/objects/{obj['id']}/preview")).status_code, 404)

    async def test_video_range_uses_partial_backend_when_available(self):
        data = b'abcdefghijklmnopqrstuvwxyz'
        obj = (await self.api_upload(name='movie.mp4', data=data)).json()
        async def selected(remote_id, target, limit, start, end):
            target.write(data[start:end + 1])
            target.seek(0)
            return True
        with patch.object(self.app.state.storage, 'download_range', new=selected, create=True), \
             patch.object(self.app.state.storage, 'download', side_effect=AssertionError('full download')):
            response = await self.client.get(f"/api/v1/objects/{obj['id']}/preview",
                                             headers={**self.headers(), 'Range': 'bytes=11-15'})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, data[11:16])
        self.assertEqual(response.headers['content-range'], 'bytes 11-15/26')

    async def test_open_ended_video_range_is_bounded_for_seek(self):
        self.app.state.settings.max_file_bytes = 6_000_000
        data = b'v' * 5_000_010
        obj = (await self.api_upload(name='long.mp4', data=data)).json()
        async def selected(remote_id, target, limit, start, end):
            target.write(data[start:end + 1])
            target.seek(0)
            return True
        with patch.object(self.app.state.storage, 'download_range', new=selected, create=True):
            response = await self.client.get(f"/api/v1/objects/{obj['id']}/preview",
                                             headers={**self.headers(), 'Range': 'bytes=0-'})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.headers['content-range'], 'bytes 0-4999999/5000010')
        self.assertEqual(len(response.content), 5_000_000)

    async def test_media_previews_range_and_head_responses(self):
        await self.login('alice')
        for name, kind, mime in [('photo.png', 'image', 'image/png'), ('movie.mp4', 'video', 'video/mp4'),
                                 ('music.mp3', 'audio', 'audio/mpeg'), ('report.pdf', 'pdf', 'application/pdf')]:
            obj = (await self.api_upload(name=name, data=b'0123456789')).json()
            page = await self.client.get(f"/api/v1/console/objects/{obj['id']}/preview")
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.json()['preview_kind'], kind)
            raw_url = f"/api/v1/objects/{obj['id']}/preview"
            full = await self.client.get(raw_url)
            self.assertEqual(full.headers['content-type'], mime)
            self.assertIn('inline;', full.headers['content-disposition'])
            partial = await self.client.get(raw_url, headers={'Range': 'bytes=2-5'})
            self.assertEqual(partial.status_code, 206)
            self.assertEqual(partial.content, b'2345')
            self.assertEqual(partial.headers['content-range'], 'bytes 2-5/10')
            self.assertEqual(partial.headers['content-length'], '4')
            self.assertEqual((await self.client.get(raw_url, headers={'Range': 'bytes=-3'})).content, b'789')
            self.assertEqual((await self.client.get(raw_url, headers={'Range': 'bytes=8-'})).content, b'89')
            self.assertEqual((await self.client.get(raw_url, headers={'Range': 'bytes=0-1000'})).content, b'0123456789')
            for invalid in ['bytes=10-', 'bytes=6-2', 'bytes=-0', 'bytes=0-1,4-5', 'nonsense', 'bytes=-', 'bytes=' + '9'*200 + '-']:
                response = await self.client.get(raw_url, headers={'Range': invalid})
                self.assertEqual(response.status_code, 416, invalid)
                self.assertEqual(response.headers['content-range'], 'bytes */10')
            mismatch = await self.client.get(raw_url, headers={'Range': 'bytes=2-4', 'If-Range': '"stale"'})
            self.assertEqual(mismatch.status_code, 200)
            self.assertEqual(mismatch.content, b'0123456789')
            with patch.object(self.app.state.storage, 'download', side_effect=AssertionError('HEAD must not download')):
                head = await self.client.head(raw_url)
                self.assertEqual(head.status_code, 200)
                self.assertEqual(head.content, b'')
                self.assertEqual(head.headers['content-length'], '10')

    async def test_public_preview_respects_visibility_and_owner_status(self):
        obj = (await self.api_upload(name='vector.svg', data=b'<svg onload="alert(1)"></svg>')).json()
        url = f"/api/v1/console/public/{obj['id']}"
        self.assertEqual((await self.anon.get(url)).status_code, 404)
        await self.client.patch(f"/api/v1/objects/{obj['id']}/visibility", headers=self.headers(), json={'visibility': 'public'})
        page = await self.anon.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertIn('<svg', page.json()['text'])
        self.assertEqual(page.json()['preview_kind'], 'text')
        self.assertNotIn('owner_id', page.json()['file'])
        raw = await self.anon.get(f"/public/{obj['id']}/preview/content")
        self.assertTrue(raw.headers['content-type'].startswith('text/plain'))
        await User.filter(id=self.alice.id).update(status='suspended')
        self.assertEqual((await self.anon.get(url)).status_code, 404)
        await User.filter(id=self.alice.id).update(status='approved')
        await self.client.patch(f"/api/v1/objects/{obj['id']}/visibility", headers=self.headers(), json={'visibility': 'private'})
        self.assertEqual((await self.anon.get(f"/public/{obj['id']}/preview/content")).status_code, 404)

    async def test_public_preview_only_blocks_download_and_revokes_old_links(self):
        obj = (await self.api_upload(name='movie.mp4', data=b'video-data')).json()
        old_link = (await self.presign(obj)).json()['url']
        update = await self.client.patch(f"/api/v1/objects/{obj['id']}/visibility",
                                         headers=self.headers(),
                                         json={'visibility': 'public', 'public_access': 'preview'})
        self.assertEqual(update.status_code, 200)
        self.assertEqual(update.json()['public_access'], 'preview')
        self.assertEqual(update.json()['public_url'], f"http://test/public/{obj['id']}/preview")
        self.assertEqual((await self.anon.get(old_link)).status_code, 403)
        self.assertEqual((await self.anon.get(f"/public/{obj['id']}")).status_code, 403)
        self.assertEqual((await self.anon.head(f"/public/{obj['id']}")).status_code, 403)
        page = await self.anon.get(f"/api/v1/console/public/{obj['id']}")
        self.assertIsNone(page.json()['download_url'])
        self.assertEqual(page.json()['preview_kind'], 'video')
        self.assertEqual((await self.anon.get(f"/public/{obj['id']}/preview/content",
                                              headers={'Range': 'bytes=0-4'})).status_code, 206)
        self.assertEqual((await self.client.get(f"/files/{obj['id']}/download",
                                                headers=self.headers())).status_code, 200)

    async def test_unsupported_format_still_downloads_and_empty_ranges_fail(self):
        obj = (await self.api_upload(name='archive.zip', data=b'PKdemo')).json()
        await self.login('alice')
        page = await self.client.get(f"/api/v1/console/objects/{obj['id']}/preview")
        self.assertEqual(page.status_code, 200)
        self.assertIsNone(page.json()['preview_kind'])
        self.assertEqual((await self.client.get(f"/api/v1/objects/{obj['id']}/preview")).status_code, 415)
        self.assertEqual((await self.presign(obj, mode='preview')).status_code, 415)
        link = (await self.presign(obj)).json()['url']
        self.assertEqual((await self.anon.get(link)).content, b'PKdemo')
        empty = (await self.api_upload(name='empty.txt', data=b'')).json()
        response = await self.anon.get((await self.presign(empty)).json()['url'], headers={'Range': 'bytes=0-'})
        self.assertEqual(response.status_code, 416)
        self.assertEqual(response.headers['content-range'], 'bytes */0')

    async def test_presigned_private_download_ownership_and_mode_binding(self):
        obj = (await self.api_upload(name='private.txt')).json()
        result = await self.presign(obj, expires_in=900)
        self.assertEqual(result.status_code, 200)
        self.assertIn('no-store', result.headers['cache-control'])
        link = result.json()
        self.assertEqual(link['expires_in'], 900)
        self.assertEqual(link['method'], 'GET')
        response = await self.anon.get(link['url'])
        self.assertEqual(response.content, b'hello')
        self.assertIn('attachment;', response.headers['content-disposition'])
        self.assertEqual((await StoredObject.get(id=obj['id'])).visibility, 'private')
        self.assertEqual((await self.anon.get('/public/' + obj['id'])).status_code, 404)
        self.assertEqual((await self.presign(obj, user=self.admin)).status_code, 404)
        split = urlsplit(link['url'])
        token = parse_qs(split.query)['token'][0]
        # A share token cannot authenticate as an API session, and a session cannot act as a share.
        self.assertEqual((await self.anon.get('/api/v1/objects', headers={'Authorization': 'Bearer ' + token})).status_code, 401)
        session_token = self.headers()['Authorization'].split(' ', 1)[1]
        self.assertEqual((await self.anon.get(split.path, params={'token': session_token})).status_code, 403)
        self.assertEqual((await self.anon.get(split.path + '/content', params={'token': token})).status_code, 403)
        other = (await self.api_upload(name='other.txt')).json()
        self.assertEqual((await self.anon.get('/shared/' + other['id'], params={'token': token})).status_code, 403)
        changed_query = await self.anon.get(link['url'] + '&mode=preview')
        self.assertIn('attachment;', changed_query.headers['content-disposition'])
        self.assertEqual((await self.anon.post(link['url'])).status_code, 405)
        for seconds in [0, -1, 604801]:
            self.assertEqual((await self.presign(obj, expires_in=seconds)).status_code, 422)

    async def test_presign_expiry_tamper_revocation_logout_and_suspension(self):
        obj = (await self.api_upload()).json()
        link = (await self.presign(obj)).json()['url']
        parsed = urlsplit(link)
        token = parse_qs(parsed.query)['token'][0]
        key = self.app.state.settings.jwt_secret_key.get_secret_value()
        # Construct an already-expired fixture with the application's signing library.
        claims = jwt.decode(token, key, algorithms=['HS256'], audience='telehost-share', issuer='telehost')
        claims.update(iat=int((datetime.now(timezone.utc) - timedelta(hours=2)).timestamp()),
                      exp=int((datetime.now(timezone.utc) - timedelta(hours=1)).timestamp()))
        expired = jwt.encode(claims, key, algorithm='HS256')
        self.assertEqual((await self.anon.get(parsed.path, params={'token': expired})).status_code, 403)
        self.assertEqual((await self.anon.get(parsed.path, params={'token': token[:-10] + 'invalid'})).status_code, 403)
        unauthorized_revoke = await self.client.post(f"/api/v1/objects/{obj['id']}/presign/revoke", headers=self.headers(self.admin))
        self.assertEqual(unauthorized_revoke.status_code, 404)
        await User.filter(id=self.alice.id).update(status='suspended')
        self.assertEqual((await self.anon.get(link)).status_code, 403)
        await User.filter(id=self.alice.id).update(status='approved')
        self.assertEqual((await self.anon.get(link)).status_code, 200)
        revoked = await self.client.post(f"/api/v1/objects/{obj['id']}/presign/revoke", headers=self.headers())
        self.assertEqual(revoked.status_code, 204)
        self.assertEqual((await self.anon.get(link)).status_code, 403)
        new_link = (await self.presign(obj)).json()['url']
        self.assertEqual((await self.anon.get(new_link)).status_code, 200)
        await self.login('alice')
        await self.client.delete('/api/v1/console/session')
        self.assertEqual((await self.anon.get(new_link)).status_code, 403)

    async def test_signed_preview_page_raw_ranges_and_session_controls(self):
        obj = (await self.api_upload(name='clip.webm', data=b'0123456789')).json()
        await self.login('alice')
        bad = await self.client.post(f"/api/v1/objects/{obj['id']}/presign", headers={'X-CSRF-Token':'wrong'}, json={})
        self.assertEqual(bad.status_code, 403)
        result = (await self.presign(obj, mode='preview')).json()
        shared = await self.anon.get(result['url'])
        self.assertEqual(shared.status_code, 200)
        self.assertIn('id="root"', shared.text)
        data = await self.anon.get('/api/v1/console/shared/' + obj['id'] + '?' + urlsplit(result['url']).query)
        self.assertEqual(data.json()['preview_kind'], 'video')
        raw = data.json()['content_url']
        partial = await self.anon.get(raw, headers={'Range':'bytes=1-3'})
        self.assertEqual(partial.content, b'123')
        self.assertEqual(partial.status_code, 206)
        self.assertEqual(partial.headers['content-type'], 'video/webm')
        self.assertEqual((await self.anon.head(raw)).headers['content-length'], '10')
        response = await self.client.post(f"/api/v1/objects/{obj['id']}/presign/revoke")
        self.assertEqual(response.status_code, 204)
        self.assertEqual((await self.anon.get(raw)).status_code, 403)
