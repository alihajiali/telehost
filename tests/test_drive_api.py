from test_console import ConsoleCase
from app.models import Folder, StoredObject


class DriveAPITest(ConsoleCase):
    async def test_trash_hides_files_and_read_links_until_restore(self):
        file = (await self.api_upload(visibility='public')).json()
        link = (await self.client.post(f"/api/v1/objects/{file['id']}/presign", headers=self.headers(), json={})).json()['url']
        result = await self.client.patch(f"/api/v1/objects/{file['id']}/trash", headers=self.headers(), json={'trashed':True})
        self.assertEqual(result.status_code,200)
        self.assertIsNotNone(result.json()['trashed_at'])
        self.assertIsNone(result.json()['public_url'])
        self.assertEqual((await self.client.get('/api/v1/objects',headers=self.headers())).json(),[])
        self.assertEqual(len((await self.client.get('/api/v1/objects?view=trash',headers=self.headers())).json()),1)
        self.assertEqual((await self.anon.get('/public/'+file['id'])).status_code,404)
        self.assertEqual((await self.anon.get(link)).status_code,403)
        self.assertEqual((await self.client.get(f"/api/v1/objects/{file['id']}/content",headers=self.headers())).status_code,404)
        self.assertEqual((await self.client.get(f"/api/v1/objects/{file['id']}/preview",headers=self.headers())).status_code,404)
        restored=await self.client.patch(f"/api/v1/objects/{file['id']}/trash",headers=self.headers(),json={'trashed':False})
        self.assertIsNone(restored.json()['trashed_at'])
        self.assertEqual((await self.anon.get('/public/'+file['id'])).content,b'hello')
        self.assertEqual((await self.anon.get(link)).status_code,403)
        self.assertEqual(self.app.state.storage.deleted,[])

    async def test_stars_filters_and_storage_are_real_and_owner_scoped(self):
        one=(await self.api_upload(name='photo.png',data=b'large-image')).json()
        two=(await self.api_upload(name='notes.txt',data=b'hi')).json()
        self.assertEqual((await self.client.patch(f"/api/v1/objects/{one['id']}/star",headers=self.headers(),json={'starred':True})).status_code,200)
        self.assertEqual((await self.client.patch(f"/api/v1/objects/{one['id']}/star",headers=self.headers(self.admin),json={'starred':False})).status_code,404)
        result=await self.client.get('/api/v1/console/items?view=starred',headers=self.headers())
        self.assertEqual([f['id'] for f in result.json()['files']],[one['id']])
        result=await self.client.get('/api/v1/console/items?kind=images',headers=self.headers())
        self.assertEqual([f['id'] for f in result.json()['files']],[one['id']])
        result=await self.client.get('/api/v1/console/items?view=search&q=notes',headers=self.headers())
        self.assertEqual(result.json()['files'][0]['id'],two['id'])
        result=await self.client.get('/api/v1/console/items?view=storage',headers=self.headers())
        self.assertEqual(result.json()['files'][0]['id'],one['id'])
        summary=await self.client.get('/api/v1/console/summary',headers=self.headers())
        self.assertEqual(summary.json()['files'],2)
        self.assertEqual(summary.json()['volume'],13)
        self.assertEqual((await self.client.get('/api/v1/console/items',headers=self.headers(self.admin))).json()['files'],[])
        self.assertEqual((await self.client.get('/api/v1/console/users',headers=self.headers())).status_code,403)
        self.assertEqual((await self.client.get('/api/v1/console/users',headers=self.headers(self.admin))).status_code,200)

    async def test_empty_folders_browse_rename_and_delete(self):
        bucket=await self.api_bucket()
        response=await self.client.post(f'/api/v1/buckets/{bucket}/folders',headers=self.headers(),json={'prefix':'projects/empty'})
        self.assertEqual(response.status_code,201,response.text)
        root=(await self.client.get(f'/api/v1/console/items?bucket_id={bucket}',headers=self.headers())).json()
        self.assertEqual(root['folders'][0]['name'],'projects')
        child=(await self.client.get(f'/api/v1/console/items?bucket_id={bucket}&prefix=projects/',headers=self.headers())).json()
        self.assertEqual(child['folders'][0]['name'],'empty')
        response=await self.client.patch(f'/api/v1/buckets/{bucket}/folders',headers=self.headers(),json={'prefix':'projects/','new_prefix':'renamed/'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(await Folder.filter(bucket_id=bucket,prefix='renamed/empty/').exists())
        response=await self.client.request('DELETE',f'/api/v1/buckets/{bucket}/folders',headers=self.headers(),json={'prefix':'renamed/'})
        self.assertEqual(response.status_code,204)
        self.assertEqual(await Folder.filter(bucket_id=bucket).count(),0)
        self.assertEqual((await self.client.post(f'/api/v1/buckets/{bucket}/folders',headers=self.headers(self.admin),json={'prefix':'stolen'})).status_code,404)

    async def test_folder_rename_moves_descendants_and_conflicts_rollback(self):
        bucket=await self.api_bucket()
        file=(await self.api_upload(bucket=bucket,prefix='old/nested',name='a.txt')).json()
        await self.api_upload(bucket=bucket,prefix='taken',name='another.txt')
        url=f'/api/v1/buckets/{bucket}/folders'
        self.assertEqual((await self.client.patch(url,headers=self.headers(),json={'prefix':'old/','new_prefix':'old/child/'})).status_code,422)
        self.assertEqual((await self.client.patch(url,headers=self.headers(),json={'prefix':'old/','new_prefix':'taken/'})).status_code,409)
        self.assertEqual((await StoredObject.get(id=file['id'])).key,'old/nested/a.txt')
        response=await self.client.patch(url,headers=self.headers(),json={'prefix':'old/','new_prefix':'new/'})
        self.assertEqual(response.status_code,200,response.text)
        moved=await StoredObject.get(id=file['id'])
        self.assertEqual(moved.key,'new/nested/a.txt')
        self.assertEqual(moved.share_version,1)
        self.assertEqual((await self.client.request('DELETE',url,headers=self.headers(),json={'prefix':'new/'})).status_code,409)

    async def test_move_between_buckets_rejects_foreign_destination(self):
        first=await self.api_bucket('first-bucket')
        second=await self.api_bucket('second-bucket')
        foreign=await self.api_bucket('foreign-bucket',self.admin)
        file=(await self.api_upload(bucket=first)).json()
        url='/api/v1/objects/'+file['id']
        self.assertEqual((await self.client.patch(url,headers=self.headers(),json={'name':file['filename'],'bucket_id':foreign})).status_code,404)
        self.assertEqual((await StoredObject.get(id=file['id'])).bucket_id.__str__(),first)
        moved=await self.client.patch(url,headers=self.headers(),json={'name':file['filename'],'bucket_id':second,'prefix':'destination'})
        self.assertEqual(moved.status_code,200,moved.text)
        self.assertEqual(moved.json()['bucket_id'],second)
        self.assertEqual(moved.json()['key'],'destination/hello.txt')
        self.assertEqual((await self.client.get(url+'/content',headers=self.headers())).content,b'hello')
