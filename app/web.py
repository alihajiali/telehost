"""Server-rendered console. API authentication remains Bearer-only."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
from uuid import UUID
from typing import Optional, Literal
from urllib.parse import urlencode, unquote, urlsplit

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from tortoise.functions import Count, Sum

from app.api import auth, objects, buckets, shares
from app.browsing import browse_bucket, normalize_prefix
from app.models import Bucket, StoredObject, User
from app.file_types import preview_info
from app.previews import inline_content, preview_context
from app.schemas import BucketCreate, LoginCredentials, ObjectRename, PresignRequest, Registration, UserStatusUpdate, VisibilityUpdate
from app.sharing import create_link, resolve_link
from app.security import current_user
from app.storage.base import StorageError

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).parent / 'templates')


def human_size(value):
    value = float(value or 0)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if value < 1024 or unit == 'TB':
            return f'{value:,.1f} {unit}'
        value /= 1024


templates.env.filters['size'] = human_size
templates.env.globals['browse_url'] = lambda bucket_id, **params: f'/buckets/{bucket_id}' + ('?' + urlencode(params) if params else '')
templates.env.globals['preview_info'] = preview_info


def secure(request):
    return request.url.scheme == 'https' or request.app.state.settings.public_base_url.startswith('https://')


def render(request, template, status_code=200, **context):
    csrf = request.cookies.get('console_csrf') or secrets.token_urlsafe(32)
    theme = request.cookies.get('console_theme', 'system')
    if theme not in ('light', 'dark', 'system'):
        theme = 'system'
    response = templates.TemplateResponse(request=request, name=template,
                                          context={'csrf': csrf, 'theme': theme, **context}, status_code=status_code)
    response.set_cookie('console_csrf', csrf, httponly=True, secure=secure(request), samesite='strict')
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    return response


async def csrf_check(request: Request, csrf: str = Form(...)):
    expected = request.cookies.get('console_csrf', '')
    if not expected or not secrets.compare_digest(expected, csrf):
        raise HTTPException(403, 'Invalid form token; reload the page')


@router.post('/preferences/theme', dependencies=[Depends(csrf_check)])
async def set_theme(request: Request, theme: Literal['light', 'dark', 'system'] = Form(...),
                    return_to: str = Form('/', alias='next', max_length=8192)):
    # Keep preference submissions on this origin, including when a page has a query string.
    try:
        parsed = urlsplit(return_to)
        decoded_path = unquote(parsed.path)
        if (parsed.scheme or parsed.netloc or not decoded_path.startswith('/') or decoded_path.startswith('//')
                or chr(92) in decoded_path or any(ord(char) < 32 for char in return_to + decoded_path)):
            return_to = '/'
    except ValueError:
        return_to = '/'
    response = RedirectResponse(return_to, status_code=303)
    response.set_cookie('console_theme', theme, max_age=31536000, httponly=True,
                        secure=secure(request), samesite='lax')
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


async def console_user(request: Request):
    token = request.cookies.get('console_session')
    try:
        return await current_user(request, HTTPAuthorizationCredentials(scheme='Bearer', credentials=token) if token else None)
    except HTTPException as exc:
        raise HTTPException(303, headers={'Location': '/login'}) from exc


@router.get('/login')
async def login_page(request: Request):
    return render(request, 'auth.html', mode='login')


@router.get('/register')
async def register_page(request: Request):
    return render(request, 'auth.html', mode='register')


@router.post('/login', dependencies=[Depends(csrf_check)])
async def login(request: Request, username: str = Form(...), password: str = Form(...)):
    try:
        token = await auth.login(LoginCredentials(username=username, password=password), request, Response())
    except (HTTPException, ValidationError) as exc:
        message = exc.detail if isinstance(exc, HTTPException) else 'نام کاربری یا رمز عبور معتبر نیست.'
        return render(request, 'auth.html', status_code=400, mode='login', error=message)
    response = RedirectResponse('/', status_code=303)
    response.set_cookie('console_session', token.access_token, max_age=token.expires_in,
                        httponly=True, secure=secure(request), samesite='strict')
    response.headers['Cache-Control'] = 'no-store'
    return response


@router.post('/register', dependencies=[Depends(csrf_check)])
async def register(request: Request, username: str = Form(...), password: str = Form(...)):
    try:
        await auth.register(Registration(username=username, password=password))
    except (HTTPException, ValidationError) as exc:
        message = exc.detail if isinstance(exc, HTTPException) else 'نام کاربری انگلیسی و رمز عبور ۱۲ تا ۱۲۸ کاراکتری وارد کنید.'
        return render(request, 'auth.html', status_code=400, mode='register', error=message)
    return render(request, 'auth.html', mode='login', success='ثبت‌نام انجام شد. پس از تأیید مدیر می‌توانید وارد شوید.')


@router.post('/logout', dependencies=[Depends(csrf_check)])
async def logout(user: User = Depends(console_user)):
    await auth.logout(user)
    response = RedirectResponse('/login', status_code=303)
    response.delete_cookie('console_session')
    return response


async def console_admin(user: User = Depends(console_user)):
    if not user.is_admin:
        raise HTTPException(403, 'Administrator access required')
    return user


def redirect(path, **params):
    return RedirectResponse(path + ('?' + urlencode(params) if params else ''), status_code=303)


async def page_context(user, active, **context):
    return dict(user=user, active=active,
                pending_count=await User.filter(status='pending').count() if user.is_admin else 0,
                **context)


async def storage_stats(user):
    scope = StoredObject.all() if user.is_admin else StoredObject.filter(owner_id=user.id)
    totals = (await scope.annotate(files=Count('id'), volume=Sum('size')).values('files', 'volume'))[0]
    recent = await scope.filter(created_at__gte=datetime.now(timezone.utc) - timedelta(days=7)).count()
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    activity = []
    for offset in range(6, -1, -1):
        start = today - timedelta(days=offset)
        rows = await scope.filter(created_at__gte=start, created_at__lt=start + timedelta(days=1)).annotate(
            volume=Sum('size'), files=Count('id')).values('volume', 'files')
        activity.append({'label': start.strftime('%m/%d'), 'volume': rows[0]['volume'] or 0,
                         'files': rows[0]['files'] or 0})
    peak = max((day['volume'] for day in activity), default=0)
    for index, day in enumerate(activity):
        day.update(x=55 + index * 80, height=round(day['volume'] / (peak or 1) * 138, 2))
    backends = await scope.annotate(volume=Sum('size'), files=Count('id')).group_by('backend').values('backend', 'volume', 'files')
    return dict(stats=totals, recent=recent, activity=activity, peak=peak, backends=backends,
                bucket_count=await Bucket.filter(owner_id=user.id).count(),
                user_count=await User.all().count() if user.is_admin else 0)


@router.get('/')
async def dashboard(request: Request, user: User = Depends(console_user)):
    return render(request, 'dashboard.html', **await page_context(user, 'overview', **await storage_stats(user)))


@router.get('/analytics')
async def analytics(request: Request, user: User = Depends(console_user)):
    scope = StoredObject.all() if user.is_admin else StoredObject.filter(owner_id=user.id)
    leaderboard = []
    if user.is_admin:
        leaderboard = await scope.annotate(volume=Sum('size'), files=Count('id')).group_by('owner_id').order_by('-volume').limit(10).values('owner_id', 'volume', 'files')
    latest = await scope.order_by('-created_at').limit(10)
    owner_ids = {row['owner_id'] for row in leaderboard} | {obj.owner_id for obj in latest}
    names = {u.id: u.username for u in await User.filter(id__in=list(owner_ids))} if owner_ids else {}
    return render(request, 'analytics.html', **await page_context(user, 'analytics',
                  leaderboard=leaderboard, latest=latest, names=names, **await storage_stats(user)))


@router.get('/buckets')
async def bucket_list(request: Request, user: User = Depends(console_user),
                      notice: str = Query('', max_length=200), page: int = Query(1, ge=1)):
    query = Bucket.filter(owner_id=user.id)
    total = await query.count()
    owned = await query.order_by('name').offset((page - 1) * 24).limit(24)
    usage = await StoredObject.filter(owner_id=user.id, bucket_id__in=[b.id for b in owned]).annotate(
        volume=Sum('size'), files=Count('id')).group_by('bucket_id').values('bucket_id', 'volume', 'files') if owned else []
    return render(request, 'buckets.html', **await page_context(user, 'buckets', buckets=owned,
                  usage={row['bucket_id']: row for row in usage}, total=total, page=page, notice=notice))


@router.post('/buckets', dependencies=[Depends(csrf_check)])
async def create_bucket(name: str = Form(...), user: User = Depends(console_user)):
    try:
        bucket = await buckets.create_bucket(BucketCreate(name=name), user)
    except (HTTPException, ValidationError) as exc:
        message = exc.detail if isinstance(exc, HTTPException) else 'نام باکت باید ۳ تا ۶۳ کاراکتر و شامل حروف کوچک انگلیسی، عدد یا خط تیره باشد.'
        return redirect('/buckets', notice=message)
    return redirect(f'/buckets/{bucket.id}')


async def browser_page(request, user, bucket, active, prefix, q, page, notice):
    owned = await Bucket.filter(owner_id=user.id).order_by('name')
    context = await browse_bucket(bucket, user, prefix, q, page)
    return render(request, 'files.html', **await page_context(user, active, bucket=bucket,
                  buckets=owned, notice=notice, **context))


@router.get('/files')
async def file_list(request: Request, user: User = Depends(console_user), bucket_id: Optional[UUID] = None,
                    prefix: str = Query('', max_length=700), q: str = Query('', max_length=200),
                    page: int = Query(1, ge=1), notice: str = Query('', max_length=200)):
    bucket = await buckets.owned_bucket(bucket_id, user) if bucket_id else await Bucket.filter(owner_id=user.id).order_by('created_at', 'id').first()
    if bucket is None:
        return redirect('/buckets', notice='برای شروع، اولین باکت خود را بسازید.')
    return await browser_page(request, user, bucket, 'files', prefix, q, page, notice)


@router.get('/buckets/{bucket_id}')
async def bucket_page(bucket_id: UUID, request: Request, user: User = Depends(console_user),
                      prefix: str = Query('', max_length=700), q: str = Query('', max_length=200),
                      page: int = Query(1, ge=1), notice: str = Query('', max_length=200)):
    return await browser_page(request, user, await buckets.owned_bucket(bucket_id, user), 'buckets', prefix, q, page, notice)


@router.get('/buckets/{bucket_id}/settings')
async def bucket_settings(bucket_id: UUID, request: Request, user: User = Depends(console_user),
                          notice: str = Query('', max_length=200)):
    bucket = await buckets.owned_bucket(bucket_id, user)
    files = await StoredObject.filter(bucket_id=bucket.id, owner_id=user.id).count()
    return render(request, 'bucket_settings.html', **await page_context(user, 'buckets',
                  bucket=bucket, files=files, notice=notice))


@router.get('/buckets/{bucket_id}/delete')
async def confirm_bucket_delete(bucket_id: UUID, request: Request, user: User = Depends(console_user)):
    bucket = await buckets.owned_bucket(bucket_id, user)
    files = await StoredObject.filter(bucket_id=bucket.id, owner_id=user.id).count()
    return render(request, 'confirm_delete.html', **await page_context(user, 'buckets', kind='bucket',
                  item_name=bucket.name, target=f'/buckets/{bucket.id}/delete', can_delete=files == 0,
                  back_url=f'/buckets/{bucket.id}/settings', files=files, pending=False))


@router.post('/buckets/{bucket_id}/rename', dependencies=[Depends(csrf_check)])
async def rename_bucket(bucket_id: UUID, name: str = Form(...), user: User = Depends(console_user)):
    try:
        await buckets.rename_bucket(bucket_id, BucketCreate(name=name), user)
    except (HTTPException, ValidationError) as exc:
        if isinstance(exc, HTTPException) and exc.status_code == 404:
            raise
        return redirect(f'/buckets/{bucket_id}/settings', notice=exc.detail if isinstance(exc, HTTPException) else 'نام باکت معتبر نیست.')
    return redirect(f'/buckets/{bucket_id}/settings', notice='نام باکت تغییر کرد.')


@router.post('/buckets/{bucket_id}/delete', dependencies=[Depends(csrf_check)])
async def delete_bucket(bucket_id: UUID, confirm: Literal['delete'] = Form(...), user: User = Depends(console_user)):
    try:
        await buckets.delete_bucket(bucket_id, user)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise
        return redirect(f'/buckets/{bucket_id}', notice=exc.detail)
    return redirect('/buckets', notice='باکت خالی حذف شد.')


@router.get('/upload')
async def upload_page(request: Request, user: User = Depends(console_user), bucket_id: Optional[UUID] = None,
                      prefix: str = Query('', max_length=700), notice: str = Query('', max_length=200)):
    selected = await buckets.owned_bucket(bucket_id, user) if bucket_id else await Bucket.filter(owner_id=user.id).order_by('created_at', 'id').first()
    if selected is None:
        return redirect('/buckets', notice='ابتدا یک باکت برای آپلود فایل بسازید.')
    return render(request, 'upload.html', **await page_context(user, 'upload',
                  buckets=await Bucket.filter(owner_id=user.id).order_by('name'), selected=selected,
                  prefix=normalize_prefix(prefix), notice=notice, max_file_bytes=request.app.state.settings.max_file_bytes))


@router.post('/upload', dependencies=[Depends(csrf_check)])
async def upload(request: Request, user: User = Depends(console_user), file: UploadFile = File(...),
                 prefix: str = Form(''), bucket_id: Optional[UUID] = Form(None),
                 visibility: Literal['private', 'public'] = Form('private')):
    selected = await buckets.owned_bucket(bucket_id, user) if bucket_id else await buckets.default_bucket(user)
    try:
        obj = await objects.upload(request, file, prefix, None, user, selected.id, visibility)
    except (HTTPException, StorageError) as exc:
        message = str(exc.detail) if isinstance(exc, HTTPException) else 'ارتباط با فضای ذخیره‌سازی ناموفق بود. دوباره تلاش کنید.'
        return redirect('/upload', bucket_id=selected.id, notice=message)
    return redirect(f'/buckets/{selected.id}', prefix=obj.key.rpartition('/')[0], notice='فایل با موفقیت آپلود شد.')


@router.get('/files/{object_id}/download')
async def download(object_id: UUID, request: Request, user: User = Depends(console_user)):
    return await objects.download(object_id, request, user)


async def file_page(request, user, obj, notice='', share=None):
    bucket = await buckets.owned_bucket(obj.bucket_id, user)
    return render(request, 'file_detail.html', **await page_context(user, 'files',
                  file=obj, bucket=bucket, notice=notice, prefix=obj.key.rpartition('/')[0],
                  preview_kind=preview_info(obj.filename)['kind'], share=share))


@router.get('/files/{object_id}')
async def file_detail(object_id: UUID, request: Request, user: User = Depends(console_user),
                      notice: str = Query('', max_length=200)):
    return await file_page(request, user, await objects.metadata(object_id, user), notice)


@router.get('/files/{object_id}/rename')
async def rename_page(object_id: UUID, request: Request, user: User = Depends(console_user),
                      notice: str = Query('', max_length=200)):
    obj = await objects.metadata(object_id, user)
    if obj.deleting:
        return redirect(f'/files/{object_id}', notice='حذف این فایل در انتظار تکمیل است.')
    return render(request, 'rename_file.html', **await page_context(user, 'files', file=obj,
                  prefix=obj.key.rpartition('/')[0], notice=notice))


@router.post('/files/{object_id}/rename', dependencies=[Depends(csrf_check)])
async def rename_file(object_id: UUID, name: str = Form(...), prefix: str = Form(''),
                      user: User = Depends(console_user)):
    try:
        await objects.rename(object_id, ObjectRename(name=name, prefix=prefix), user)
    except (HTTPException, ValidationError) as exc:
        if isinstance(exc, HTTPException) and exc.status_code == 404:
            raise
        if isinstance(exc, HTTPException) and exc.status_code == 409:
            message = 'نام تکراری است یا حذف فایل در انتظار تکمیل است.'
        else:
            message = 'نام یا مسیر فایل معتبر نیست.'
        return redirect(f'/files/{object_id}/rename', notice=message)
    return redirect(f'/files/{object_id}', notice='نام و مسیر فایل به‌روزرسانی شد.')


@router.get('/files/{object_id}/delete')
async def confirm_file_delete(object_id: UUID, request: Request, user: User = Depends(console_user)):
    obj = await objects.metadata(object_id, user)
    return render(request, 'confirm_delete.html', **await page_context(user, 'files', kind='file',
                  item_name=obj.filename, target=f'/files/{obj.id}/delete', can_delete=True,
                  back_url=f'/files/{obj.id}', files=0, pending=obj.deleting))


@router.post('/files/{object_id}/delete', dependencies=[Depends(csrf_check)])
async def delete_file(object_id: UUID, request: Request, confirm: Literal['delete'] = Form(...),
                      user: User = Depends(console_user)):
    obj = await objects.metadata(object_id, user)
    bucket_id, prefix = obj.bucket_id, obj.key.rpartition('/')[0]
    try:
        await objects.delete(object_id, request, user)
    except (HTTPException, StorageError) as exc:
        if isinstance(exc, HTTPException) and exc.status_code == 404:
            raise
        message = ('پاک‌سازی فایل در پیام‌رسان کامل نشد. برای تکمیل حذف دوباره تلاش کنید.'
                   if isinstance(exc, HTTPException) and exc.status_code == 502 else
                   'حذف فایل انجام نشد. تنظیمات و ارتباط فضای ذخیره‌سازی را بررسی کنید.')
        if isinstance(exc, HTTPException) and (exc.headers or {}).get('X-Deletion-State') == 'destination-required':
            message = 'مقصد حذف این فایل قدیمی ثبت نشده است. مدیر سرویس باید چت اصلی آن را در تنظیمات مشخص کند.'
        return redirect(f'/files/{object_id}', notice=message)
    return redirect(f'/buckets/{bucket_id}', prefix=prefix, notice='فایل حذف شد.')


@router.get('/files/{object_id}/preview')
async def preview_page(object_id: UUID, request: Request, user: User = Depends(console_user)):
    obj = await objects.metadata(object_id, user)
    context = await preview_context(request, obj, f'/files/{object_id}/preview/content')
    return render(request, 'preview.html', **await page_context(user, 'files', file=obj, **context))


@router.head('/files/{object_id}/preview/content')
@router.get('/files/{object_id}/preview/content')
async def preview_content(object_id: UUID, request: Request, user: User = Depends(console_user)):
    return await inline_content(request, await objects.metadata(object_id, user))


@router.post('/files/{object_id}/presign', dependencies=[Depends(csrf_check)])
async def presign(object_id: UUID, request: Request, user: User = Depends(console_user),
                  expires_in: int = Form(3600, ge=1, le=604800), mode: Literal['download', 'preview'] = Form('download')):
    obj = await objects.metadata(object_id, user)
    try:
        share = await create_link(obj, user, request.app.state.settings, PresignRequest(expires_in=expires_in, mode=mode))
    except HTTPException as exc:
        if exc.status_code != 415:
            raise
        return redirect(f'/files/{object_id}', notice='این فرمت پیش‌نمایش ندارد. لینک دانلود بسازید.')
    return await file_page(request, user, obj, 'لینک موقت آماده است.', share)


@router.post('/files/{object_id}/presign/revoke', dependencies=[Depends(csrf_check)])
async def revoke_links(object_id: UUID, user: User = Depends(console_user)):
    await shares.revoke(object_id, user)
    return redirect(f'/files/{object_id}', notice='تمام لینک‌های موقت قبلی این فایل باطل شدند.')


@router.post('/files/{object_id}/visibility', dependencies=[Depends(csrf_check)])
async def visibility(object_id: UUID, visibility: Literal['private', 'public'] = Form(...), user: User = Depends(console_user)):
    await objects.change_visibility(object_id, VisibilityUpdate(visibility=visibility), user)
    return redirect(f'/files/{object_id}', notice='سطح دسترسی فایل تغییر کرد.')


async def public_object(object_id):
    obj = await StoredObject.get_or_none(id=object_id, visibility='public', deleting=False)
    if obj is None or not await User.filter(id=obj.owner_id, status='approved').exists():
        raise HTTPException(404, 'File not found', headers={'Cache-Control': 'no-store'})
    return obj


@router.head('/public/{object_id}')
@router.get('/public/{object_id}')
async def public_download(object_id: UUID, request: Request):
    return await objects.content(request, await public_object(object_id))


@router.get('/public/{object_id}/preview')
async def public_preview(object_id: UUID, request: Request):
    obj = await public_object(object_id)
    context = await preview_context(request, obj, f'/public/{object_id}/preview/content')
    return render(request, 'shared_preview.html', file=obj, download_url=f'/public/{object_id}', **context)


@router.head('/public/{object_id}/preview/content')
@router.get('/public/{object_id}/preview/content')
async def public_preview_content(object_id: UUID, request: Request):
    return await inline_content(request, await public_object(object_id))


@router.head('/shared/{object_id}')
@router.get('/shared/{object_id}')
async def shared_file(object_id: UUID, request: Request, token: str = Query(..., min_length=1, max_length=4096)):
    obj, mode = await resolve_link(request, object_id, token)
    if mode == 'download':
        return await objects.content(request, obj)
    if request.method == 'HEAD':
        response = Response(headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'}, media_type='text/html')
        # HTML length is unknown without rendering/downloading text previews.
        del response.headers['Content-Length']
        return response
    context = await preview_context(request, obj, f'/shared/{object_id}/content?' + urlencode({'token': token}))
    return render(request, 'shared_preview.html', file=obj, download_url=None, **context)


@router.head('/shared/{object_id}/content')
@router.get('/shared/{object_id}/content')
async def shared_content(object_id: UUID, request: Request, token: str = Query(..., min_length=1, max_length=4096)):
    obj, mode = await resolve_link(request, object_id, token)
    if mode != 'preview':
        raise HTTPException(403, 'This link is scoped to downloads', headers={'Cache-Control': 'no-store'})
    return await inline_content(request, obj)


@router.get('/admin/users')
async def users_page(request: Request, user: User = Depends(console_admin), page: int = Query(1, ge=1),
                     status: Literal['all', 'pending', 'approved', 'rejected', 'suspended'] = 'all'):
    query = User.all() if status == 'all' else User.filter(status=status)
    total = await query.count()
    users = await query.order_by('-created_at', '-id').offset((page - 1) * 25).limit(25)
    usage = await StoredObject.filter(owner_id__in=[u.id for u in users]).annotate(
        volume=Sum('size'), files=Count('id')).group_by('owner_id').values('owner_id', 'volume', 'files') if users else []
    return render(request, 'users.html', **await page_context(user, 'users', users=users,
                  usage={row['owner_id']: row for row in usage}, total=total, page=page, status=status))


@router.post('/admin/users/{user_id}/status', dependencies=[Depends(csrf_check)])
async def change_status(user_id: UUID, status: str = Form(...), user: User = Depends(console_admin)):
    try:
        body = UserStatusUpdate(status=status)
    except ValidationError:
        raise HTTPException(422, 'Invalid account status')
    await auth.change_status(user_id, body, user)
    return redirect('/admin/users')
