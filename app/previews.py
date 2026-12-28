"""Shared, bounded text preview and safe inline response preparation."""
import asyncio

from fastapi import HTTPException

from app.api.objects import content, fetch_object
from app.file_types import TEXT_PREVIEW_BYTES, preview_info
from app.office import inspect_office, MAX_OFFICE_BYTES
from app.onlyoffice import enabled as onlyoffice_enabled


async def preview_context(request, obj, content_url):
    if obj.deleting or obj.trashed_at:
        raise HTTPException(404, 'Object deletion is pending', headers={'Cache-Control': 'no-store'})
    info = preview_info(obj.filename)
    result = dict(preview_kind=info['kind'], content_url=content_url, text='', truncated=False)
    if info['kind'] == 'text':
        target = await fetch_object(request, obj)
        try:
            data = await asyncio.to_thread(target.read, TEXT_PREVIEW_BYTES + 1)
        finally:
            target.close()
        result.update(text=data[:TEXT_PREVIEW_BYTES].decode('utf-8-sig', errors='replace'),
                      truncated=len(data) > TEXT_PREVIEW_BYTES)
    if info['kind'] == 'office':
        result['office_editor_available'] = onlyoffice_enabled(request.app.state.settings)
        if obj.size > MAX_OFFICE_BYTES:
            result['office_error'] = 'ویرایش سریع برای فایل‌های Office تا ۲۰ مگابایت در دسترس است.'
        else:
            target = await fetch_object(request, obj)
            try: data = await asyncio.to_thread(target.read, MAX_OFFICE_BYTES + 1)
            finally: target.close()
            result.update(inspect_office(data, obj.filename))
    return result


async def inline_content(request, obj):
    info = preview_info(obj.filename)
    if not info['kind']:
        raise HTTPException(415, 'This file format has no inline preview', headers={'Cache-Control': 'no-store'})
    return await content(request, obj, inline=True, media_type=info['media_type'])
