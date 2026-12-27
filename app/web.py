"""Server-rendered console. API authentication remains Bearer-only."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from tortoise.functions import Count, Sum

from app.api import auth, objects
from app.models import StoredObject, User
from app.schemas import LoginCredentials, Registration, UserStatusUpdate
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


def secure(request):
    return request.url.scheme == 'https' or request.app.state.settings.public_base_url.startswith('https://')


def render(request, template, status_code=200, **context):
    csrf = request.cookies.get('console_csrf') or secrets.token_urlsafe(32)
    response = templates.TemplateResponse(request=request, name=template,
                                          context={'csrf': csrf, **context}, status_code=status_code)
    response.set_cookie('console_csrf', csrf, httponly=True, secure=secure(request), samesite='strict')
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'none'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    return response


async def csrf_check(request: Request, csrf: str = Form(...)):
    expected = request.cookies.get('console_csrf', '')
    if not expected or not secrets.compare_digest(expected, csrf):
        raise HTTPException(403, 'Invalid form token; reload the page')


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


@router.get('/')
async def dashboard(request: Request, user: User = Depends(console_user),
                    q: str = Query('', max_length=200), page: int = Query(1, ge=1),
                    users_page: int = Query(1, ge=1, le=1000000),
                    notice: str = Query('', max_length=200)):
    owned = StoredObject.filter(owner_id=user.id)
    scope = StoredObject.all() if user.is_admin else owned
    totals = await scope.annotate(files=Count('id'), volume=Sum('size')).values('files', 'volume')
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
    files_query = owned.filter(key__icontains=q)
    total_files = await files_query.count()
    files = await files_query.order_by('-created_at', '-id').offset((page - 1) * 25).limit(25)
    pending, users, leaderboard, latest = [], [], [], []
    user_page = users_page
    user_count = 0
    if user.is_admin:
        pending = await User.filter(status='pending').order_by('created_at').limit(50)
        user_count = await User.all().count()
        users = await User.all().order_by('-created_at').offset((user_page - 1) * 25).limit(25)
        leaderboard = await StoredObject.all().annotate(volume=Sum('size'), files=Count('id')).group_by('owner_id').order_by('-volume').limit(10).values('owner_id', 'volume', 'files')
        latest = await StoredObject.all().order_by('-created_at').limit(10)
    owner_ids = {row['owner_id'] for row in leaderboard} | {obj.owner_id for obj in latest} | {u.id for u in users}
    names = {u.id: u.username for u in await User.filter(id__in=list(owner_ids))} if owner_ids else {}
    usage = await StoredObject.filter(owner_id__in=[u.id for u in users]).annotate(volume=Sum('size'), files=Count('id')).group_by('owner_id').values('owner_id', 'volume', 'files') if users else []
    return render(request, 'dashboard.html', user=user, stats=totals[0], recent=recent, files=files,
                  q=q, page=page, total_files=total_files, pending=pending, users=users,
                  user_count=user_count, user_page=user_page, usage={row['owner_id']: row for row in usage},
                  pending_count=await User.filter(status='pending').count() if user.is_admin else 0,
                  leaderboard=leaderboard, latest=latest, names=names, notice=notice,
                  activity=activity, peak=peak, backends=backends,
                  max_file_bytes=request.app.state.settings.max_file_bytes)


@router.post('/upload', dependencies=[Depends(csrf_check)])
async def upload(request: Request, user: User = Depends(console_user), file: UploadFile = File(...), prefix: str = Form('')):
    from urllib.parse import urlencode
    try:
        await objects.upload(request, file, prefix, None, user)
        message = 'فایل با موفقیت آپلود شد.'
    except (HTTPException, StorageError) as exc:
        message = str(exc.detail) if isinstance(exc, HTTPException) else 'ارتباط با فضای ذخیره‌سازی ناموفق بود. دوباره تلاش کنید.'
    return RedirectResponse('/?' + urlencode({'notice': message}), status_code=303)


@router.get('/files/{object_id}/download')
async def download(object_id: UUID, request: Request, user: User = Depends(console_user)):
    return await objects.download(object_id, request, user)


@router.post('/users/{user_id}/status', dependencies=[Depends(csrf_check)])
async def change_status(user_id: UUID, status: str = Form(...), user: User = Depends(console_user)):
    if not user.is_admin:
        raise HTTPException(403, 'Administrator access required')
    try:
        body = UserStatusUpdate(status=status)
    except ValidationError:
        raise HTTPException(422, 'Invalid account status')
    await auth.change_status(user_id, body, user)
    return RedirectResponse('/#users', status_code=303)
