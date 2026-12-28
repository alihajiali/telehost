from io import BytesIO
from zipfile import ZipFile
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from test_console import ConsoleCase
from app.office import inspect_office, edit_office, create_office
from app.schemas import OfficeChange


def package(path, xml):
    output = BytesIO()
    with ZipFile(output, 'w') as archive:
        archive.writestr(path, xml)
        archive.writestr('[Content_Types].xml', '<Types/>')
    return output.getvalue()


class OfficeTest(ConsoleCase):
    async def test_create_office_files_in_selected_folder(self):
        self.app.state.settings.max_file_bytes = 100_000
        self.assertIn('سند جدید', [p.text for p in Document(BytesIO(create_office('word'))).paragraphs])
        self.assertEqual(load_workbook(BytesIO(create_office('sheet'))).active['A1'].value, 'برگه جدید')
        self.assertEqual(Presentation(BytesIO(create_office('slides'))).slides[0].shapes[0].text, 'اسلاید جدید')
        bucket = await self.api_bucket()
        for kind, extension in [('word', 'docx'), ('sheet', 'xlsx'), ('slides', 'pptx')]:
            with self.subTest(kind=kind):
                result = await self.client.post('/api/v1/office/create', headers=self.headers(),
                                                json={'kind': kind, 'bucket_id': bucket, 'prefix': 'work/'})
                self.assertEqual(result.status_code, 201, result.text)
                item = result.json()
                self.assertEqual(item['bucket_id'], bucket)
                self.assertEqual(item['visibility'], 'private')
                self.assertTrue(item['key'].startswith('work/'))
                self.assertTrue(item['filename'].endswith('.' + extension))
                preview = await self.client.get(f"/api/v1/console/objects/{item['id']}/preview", headers=self.headers())
                self.assertEqual(preview.status_code, 200, preview.text)
                self.assertEqual(preview.json()['office_kind'], kind)
                self.assertTrue(preview.json()['sections'][0]['items'])
                content = await self.client.get(f"/api/v1/objects/{item['id']}/content", headers=self.headers())
                self.assertEqual(inspect_office(content.content, item['filename'])['office_kind'], kind)
        foreign = await self.api_bucket('other-office', self.admin)
        denied = await self.client.post('/api/v1/office/create', headers=self.headers(),
                                        json={'kind': 'word', 'bucket_id': foreign})
        self.assertEqual(denied.status_code, 404)

    async def test_docx_preview_and_save_new_copy_without_changing_original(self):
        data = package('word/document.xml', '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Original text</w:t></w:r></w:p></w:body></w:document>')
        obj = (await self.api_upload(name='notes.docx', data=data)).json()
        page = await self.client.get(f"/api/v1/console/objects/{obj['id']}/preview", headers=self.headers())
        self.assertEqual(page.status_code, 200, page.text)
        self.assertEqual(page.json()['sections'][0]['items'][0]['text'], 'Original text')
        change = {'path': 'word/document.xml', 'id': '0', 'text': 'Updated text'}
        saved = await self.client.post(f"/api/v1/objects/{obj['id']}/office-copy", headers=self.headers(),
                                       json={'changes': [change]})
        self.assertEqual(saved.status_code, 201, saved.text)
        self.assertNotEqual(saved.json()['id'], obj['id'])
        self.assertIn('edited-', saved.json()['filename'])
        self.assertEqual((await self.client.get(f"/api/v1/objects/{obj['id']}/content", headers=self.headers())).content, data)
        new_page = await self.client.get(f"/api/v1/console/objects/{saved.json()['id']}/preview", headers=self.headers())
        self.assertEqual(new_page.json()['sections'][0]['items'][0]['text'], 'Updated text')
        self.assertEqual((await self.client.post(f"/api/v1/objects/{obj['id']}/office-copy",
                                                headers=self.headers(self.admin), json={'changes': [change]})).status_code, 404)

    async def test_sheet_and_slides_keep_package_structure(self):
        fixtures = [
            ('sheet.xlsx', 'xl/worksheets/sheet1.xml', '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Before</t></is></c></row></sheetData></worksheet>', 'A1'),
            ('slides.pptx', 'ppt/slides/slide1.xml', '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:sp><a:t>Before</a:t></p:sp></p:sld>', '0'),
        ]
        for filename, path, xml, item_id in fixtures:
            with self.subTest(filename=filename):
                original = package(path, xml)
                self.assertEqual(inspect_office(original, filename)['sections'][0]['items'][0]['text'], 'Before')
                edited = edit_office(original, filename, [OfficeChange(path=path, id=item_id, text='After')])
                self.assertEqual(inspect_office(edited, filename)['sections'][0]['items'][0]['text'], 'After')
                with ZipFile(BytesIO(edited)) as archive:
                    self.assertIn('[Content_Types].xml', archive.namelist())
