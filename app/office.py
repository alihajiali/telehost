"""Bounded, plain-text editing for modern Office ZIP packages."""
import re
from io import BytesIO
from pathlib import PurePath
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from fastapi import HTTPException

MAX_OFFICE_BYTES = 20_000_000
MAX_XML_BYTES = 8_000_000
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
P = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
S = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def office_kind(filename):
    return {'.docx': 'word', '.xlsx': 'sheet', '.pptx': 'slides'}.get(PurePath(filename).suffix.lower())


def _parts(archive, kind):
    names = archive.namelist()
    if kind == 'word':
        return ['word/document.xml'] if 'word/document.xml' in names else []
    if kind == 'sheet':
        pattern = r'xl/worksheets/sheet[0-9]+\.xml'
    else:
        pattern = r'ppt/slides/slide[0-9]+\.xml'
    return sorted((name for name in names if re.fullmatch(pattern, name)),
                  key=lambda name: int(re.search(r'([0-9]+)\.xml$', name).group(1)))[:50]


def _xml(archive, name):
    info = archive.getinfo(name)
    if info.file_size > MAX_XML_BYTES:
        raise HTTPException(413, 'Office document is too complex for quick editing')
    return ET.fromstring(archive.read(name))


def _shared_strings(archive):
    if 'xl/sharedStrings.xml' not in archive.namelist():
        return []
    root = _xml(archive, 'xl/sharedStrings.xml')
    return [''.join(node.itertext()) for node in root.findall(f'{S}si')]


def inspect_office(data, filename):
    kind = office_kind(filename)
    if not kind or len(data) > MAX_OFFICE_BYTES:
        raise HTTPException(415, 'Office quick editor supports DOCX, XLSX, and PPTX up to 20 MB')
    try:
        with ZipFile(BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > 2000 or sum(info.file_size for info in infos) > 100_000_000:
                raise HTTPException(413, 'Office document is too complex for quick editing')
            parts = _parts(archive, kind)
            if not parts:
                raise HTTPException(422, 'Invalid Office document')
            shared = _shared_strings(archive) if kind == 'sheet' else []
            sections = []
            for index, name in enumerate(parts):
                root = _xml(archive, name)
                items = []
                if kind == 'word':
                    for number, node in enumerate(root.iter(f'{W}p')):
                        text = ''.join(t.text or '' for t in node.iter(f'{W}t'))
                        if text.strip(): items.append({'id': str(number), 'text': text})
                        if len(items) >= 500: break
                elif kind == 'slides':
                    for number, node in enumerate(root.iter(f'{P}sp')):
                        text = ''.join(t.text or '' for t in node.iter(f'{A}t'))
                        if text.strip(): items.append({'id': str(number), 'text': text})
                        if len(items) >= 500: break
                else:
                    for node in root.iter(f'{S}c'):
                        ref = node.get('r', '')
                        if not re.fullmatch(r'[A-Z]{1,3}[1-9][0-9]*', ref): continue
                        value = node.find(f'{S}v')
                        if node.get('t') == 's' and value is not None:
                            try: text = shared[int(value.text or '')]
                            except (ValueError, IndexError): text = ''
                        elif node.get('t') == 'inlineStr':
                            text = ''.join(t.text or '' for t in node.iter(f'{S}t'))
                        else:
                            text = value.text or '' if value is not None else ''
                        items.append({'id': ref, 'text': text})
                        if len(items) >= 500: break
                sections.append({'path': name, 'title': 'سند' if kind == 'word' else f'اسلاید {index + 1}' if kind == 'slides' else f'برگه {index + 1}', 'items': items})
            return {'office_kind': kind, 'sections': sections}
    except (BadZipFile, ET.ParseError, KeyError) as exc:
        raise HTTPException(422, 'Invalid Office document') from exc


def edit_office(data, filename, changes):
    document = inspect_office(data, filename)
    allowed = {(section['path'], item['id']) for section in document['sections'] for item in section['items']}
    updates = {}
    for change in changes:
        key = (change.path, change.id)
        if key not in allowed:
            raise HTTPException(422, 'Office edit target does not exist')
        updates[key] = change.text
    output = BytesIO()
    with ZipFile(BytesIO(data)) as original, ZipFile(output, 'w') as rewritten:
        for info in original.infolist():
            content = original.read(info.filename)
            if any(path == info.filename for path, _ in updates):
                root = ET.fromstring(content)
                kind = document['office_kind']
                nodes = list(root.iter(f'{W}p' if kind == 'word' else f'{P}sp' if kind == 'slides' else f'{S}c'))
                for (path, item_id), text in updates.items():
                    if path != info.filename: continue
                    node = next((n for n in nodes if n.get('r') == item_id), None) if kind == 'sheet' else nodes[int(item_id)]
                    if kind == 'sheet':
                        for child in list(node):
                            if child.tag in (f'{S}v', f'{S}f', f'{S}is'): node.remove(child)
                        node.set('t', 'inlineStr')
                        ET.SubElement(ET.SubElement(node, f'{S}is'), f'{S}t').text = text
                    else:
                        tags = list(node.iter(f'{W}t' if kind == 'word' else f'{A}t'))
                        if not tags: continue
                        tags[0].text = text
                        if kind == 'word': tags[0].set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
                        for tag in tags[1:]: tag.text = ''
                content = ET.tostring(root, encoding='utf-8', xml_declaration=True)
            rewritten.writestr(info, content, compress_type=info.compress_type or ZIP_DEFLATED)
    return output.getvalue()


def create_office(kind):
    """Use complete OOXML templates so new files open in office suites."""
    output = BytesIO()
    if kind == 'word':
        from docx import Document
        document = Document()
        document.add_paragraph('سند جدید')
        document.save(output)
    elif kind == 'sheet':
        from openpyxl import Workbook
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'برگه ۱'
        sheet['A1'] = 'برگه جدید'
        workbook.save(output)
    elif kind == 'slides':
        from pptx import Presentation
        from pptx.util import Inches, Pt
        presentation = Presentation()
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1))
        run = box.text_frame.paragraphs[0].add_run()
        run.text = 'اسلاید جدید'
        run.font.size = Pt(32)
        presentation.save(output)
    else:
        raise ValueError('Unsupported Office kind')
    return output.getvalue()
