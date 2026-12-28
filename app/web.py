"""React console delivery, secure browser sessions, and public read routes."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
from typing import Literal, Optional
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials
from tortoise.expressions import Q
from tortoise.functions import Count, Sum

from app.api import auth, objects
from app.browsing import browse_bucket
from app.file_types import AUDIO_TYPES, IMAGE_TYPES, VIDEO_TYPES, preview_info
from app.models import Bucket, StoredObject, User
from app.previews import inline_content, preview_context
from app.schemas import BucketInfo, LoginCredentials, ObjectInfo
from app.security import admin_user, current_user, require_csrf
from app.sharing import resolve_link

router = APIRouter()
DIST = Path(__file__).resolve().parent.parent / 'frontend' / 'dist'


def secure(request):
    return request.url.scheme == 'https' or request.app.state.settings.public_base_url.startswith('https://')


def private_headers(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


def spa(request: Request):
    index = DIST / 'index.html'
    if not index.is_file():
        raise HTTPException(503, 'Frontend is not built. Run npm ci && npm run build in frontend/.')
    response = FileResponse(index, media_type='text/html')
    private_headers(response)
    response.headers['X-Frame-Options'] = 'DENY'
    office_origin = request.app.state.settings.onlyoffice_public_url if getattr(request.app.state.settings, 'onlyoffice_public_url', None) else ''
    office = ' ' + office_origin.rstrip('/') if office_origin else ''
    response.headers['Content-Security-Policy'] = f"default-src 'self'; script-src 'self'{office}; style-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; frame-src 'self' blob:{office}; object-src 'none'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; connect-src 'self'{office}"
    return response


@router.get('/api/v1/console/bootstrap', tags=['Console'])
async def bootstrap(request: Request, response: Response):
    csrf = request.cookies.get('console_csrf') or secrets.token_urlsafe(32)
    response.set_cookie('console_csrf', csrf, httponly=True, secure=secure(request), samesite='strict')
    private_headers(response)
    user = None
    if request.cookies.get('console_session'):
        try: user = await current_user(request, HTTPAuthorizationCredentials(scheme='Bearer', credentials=request.cookies['console_session']))
        except HTTPException: pass
    return {'csrf': csrf, 'user': auth.UserInfo.model_validate(user) if user else None,
            'max_file_bytes': request.app.state.settings.max_file_bytes,
            'theme': request.cookies.get('console_theme', 'system')}


@router.post('/api/v1/console/session', tags=['Console'], dependencies=[Depends(require_csrf)])
async def login(body: LoginCredentials, request: Request, response: Response):
    token = await auth.login(body, request, response)
    response.set_cookie('console_session', token.access_token, max_age=token.expires_in,
                        httponly=True, secure=secure(request), samesite='strict')
    private_headers(response)
    user = await User.get(username=body.username.lower())
    return auth.UserInfo.model_validate(user)


@router.delete('/api/v1/console/session', status_code=204, tags=['Console'])
async def logout(user: User = Depends(current_user)):
    await auth.logout(user)
    response = Response(status_code=204)
    response.delete_cookie('console_session')
    return private_headers(response)


@router.get('/api/v1/console/summary', tags=['Console'])
async def summary(request: Request, user: User = Depends(current_user)):
    query = StoredObject.filter(owner_id=user.id)
    stats = (await query.annotate(files=Count('id'), volume=Sum('size')).values('files', 'volume'))[0]
    trash = await query.filter(trashed_at__not_isnull=True).count()
    return {**stats, 'volume': stats['volume'] or 0, 'trash': trash,
            'buckets': await Bucket.filter(owner_id=user.id).count(),
            'pending_users': await User.filter(status='pending').count() if user.is_admin else 0,
            'max_file_bytes': request.app.state.settings.max_file_bytes}


@router.get('/api/v1/console/items', tags=['Console'])
async def items(user: User = Depends(current_user), bucket_id: Optional[UUID] = None,
                prefix: str = Query('', max_length=698), q: str = Query('', max_length=200),
                view: Literal['drive','home','recent','starred','shared','trash','storage','search'] = 'drive',
                page: int = Query(1, ge=1), sort: Literal['name','date','size'] = 'name',
                direction: Literal['asc','desc'] = 'asc', kind: Literal['all','images','video','audio','pdf','documents'] = 'all',
                modified: Literal['any','today','week','month'] = 'any', visibility: Literal['any','public','private'] = 'any'):
    bucket = None
    if bucket_id:
        from app.api.buckets import owned_bucket
        bucket = await owned_bucket(bucket_id, user)
    if bucket and view == 'drive' and not q and kind == 'all' and modified == 'any' and visibility == 'any' and sort == 'name':
        result = await browse_bucket(bucket, user, prefix, page=page, page_size=50, order_desc=direction=='desc')
        return {'files': [ObjectInfo.model_validate(e['file']) for e in result['entries'] if e['kind']=='file'],
                'folders': [e['folder'] for e in result['entries'] if e['kind']=='folder'],
                'total': result['total_entries'], 'has_more': page*50<result['total_entries'],
                'bucket': BucketInfo.model_validate(bucket), 'crumbs': result['crumbs']}
    query = StoredObject.filter(owner_id=user.id, key__icontains=q)
    query = query.filter(trashed_at__not_isnull=True) if view == 'trash' else query.filter(trashed_at=None)
    if bucket_id: query = query.filter(bucket_id=bucket_id, key__startswith=prefix)
    if view == 'starred': query = query.filter(starred=True)
    if view == 'shared': query = query.filter(visibility='public')
    if visibility != 'any': query = query.filter(visibility=visibility)
    if modified != 'any':
        now = datetime.now(timezone.utc)
        start = now.replace(hour=0, minute=0, second=0, microsecond=0) if modified=='today' else now-timedelta(days=7 if modified=='week' else 30)
        query = query.filter(created_at__gte=start)
    if kind != 'all':
        extensions = list(IMAGE_TYPES) if kind=='images' else list(VIDEO_TYPES) if kind=='video' else list(AUDIO_TYPES) if kind=='audio' else ['.pdf'] if kind=='pdf' else ['.txt','.md','.json','.csv','.doc','.docx','.xls','.xlsx','.ppt','.pptx']
        condition = Q(filename__iendswith=extensions[0])
        for ext in extensions[1:]: condition |= Q(filename__iendswith=ext)
        query = query.filter(condition)
    total = await query.count()
    field = 'filename' if sort=='name' else 'size' if sort=='size' else 'created_at'
    if view in ('recent','home'): field, direction = 'opened_at', 'desc'
    if view=='storage': field, direction = 'size', 'desc'
    files = await query.order_by(('-' if direction=='desc' else '')+field, '-created_at', 'id').offset((page-1)*50).limit(50)
    return {'files':[ObjectInfo.model_validate(f) for f in files], 'folders':[], 'total':total,
            'has_more':page*50<total, 'bucket':BucketInfo.model_validate(bucket) if bucket else None, 'crumbs':[]}


@router.get('/api/v1/console/analytics', tags=['Console'])
async def analytics(user: User = Depends(current_user)):
    scope = StoredObject.all() if user.is_admin else StoredObject.filter(owner_id=user.id)
    stats = (await scope.annotate(files=Count('id'), volume=Sum('size')).values('files','volume'))[0]
    today = datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0)
    activity = []
    for i in range(6,-1,-1):
        start = today-timedelta(days=i)
        row = (await scope.filter(created_at__gte=start,created_at__lt=start+timedelta(days=1)).annotate(files=Count('id'),volume=Sum('size')).values('files','volume'))[0]
        activity.append({'date':start.isoformat(), 'files':row['files'], 'volume':row['volume'] or 0})
    usage = []
    if user.is_admin:
        usage = await scope.annotate(volume=Sum('size'),files=Count('id')).group_by('owner_id').order_by('-volume').limit(10).values('owner_id','volume','files')
        names = {str(u.id):u.username for u in await User.filter(id__in=[r['owner_id'] for r in usage])}
        for row in usage: row['username'] = names.get(str(row['owner_id']), '—')
    return {**stats,'volume':stats['volume'] or 0,'activity':activity,'users':usage,'is_admin':user.is_admin}


@router.get('/api/v1/console/users', tags=['Console'])
async def users(user: User = Depends(admin_user), status: str = 'all', page: int = Query(1, ge=1)):
    query = User.all() if status=='all' else User.filter(status=status)
    total = await query.count()
    rows = await query.order_by('-created_at','id').offset((page-1)*50).limit(50)
    usage = await StoredObject.filter(owner_id__in=[u.id for u in rows]).annotate(volume=Sum('size'),files=Count('id')).group_by('owner_id').values('owner_id','volume','files') if rows else []
    by_id = {r['owner_id']:r for r in usage}
    return {'users':[{**auth.UserInfo.model_validate(u).model_dump(), 'volume':by_id.get(u.id,{}).get('volume',0) or 0,
                      'files':by_id.get(u.id,{}).get('files',0)} for u in rows], 'total':total, 'has_more':page*50<total}


@router.get('/api/v1/console/objects/{object_id}/preview', tags=['Console'])
async def preview_data(object_id: UUID, request: Request, user: User = Depends(current_user)):
    obj = await objects.metadata(object_id,user)
    obj.opened_at = datetime.now(timezone.utc)
    await obj.save(update_fields=['opened_at'])
    context = await preview_context(request,obj,f'/api/v1/objects/{obj.id}/preview')
    return {'file':ObjectInfo.model_validate(obj), **context}


async def public_object(object_id):
    obj = await StoredObject.get_or_none(id=object_id,visibility='public',deleting=False,trashed_at=None)
    if obj is None or not await User.filter(id=obj.owner_id,status='approved').exists():
        raise HTTPException(404,'File not found',headers={'Cache-Control':'no-store'})
    return obj


@router.get('/api/v1/console/public/{object_id}', tags=['Console'])
async def public_preview_data(object_id: UUID, request: Request):
    obj = await public_object(object_id)
    context = await preview_context(request,obj,f'/public/{obj.id}/preview/content')
    return {'file':{'id':str(obj.id),'filename':obj.filename,'size':obj.size}, **context,
            'download_url':f'/public/{obj.id}' if obj.public_access == 'download' else None}


@router.get('/api/v1/console/shared/{object_id}', tags=['Console'])
async def shared_preview_data(object_id: UUID, request: Request, token: str = Query(...,max_length=4096)):
    obj, mode = await resolve_link(request,object_id,token)
    if mode!='preview': raise HTTPException(403,'This link is scoped to downloads')
    context = await preview_context(request,obj,f'/shared/{obj.id}/content?'+urlencode({'token':token}))
    return {'file':{'id':str(obj.id),'filename':obj.filename,'size':obj.size}, **context, 'download_url':None}


@router.head('/files/{object_id}/download', include_in_schema=False)
@router.get('/files/{object_id}/download', include_in_schema=False)
async def download(object_id: UUID, request: Request, user: User = Depends(current_user)):
    return await objects.download(object_id,request,user)


@router.head('/public/{object_id}', include_in_schema=False)
@router.get('/public/{object_id}', include_in_schema=False)
async def public_download(object_id: UUID, request: Request):
    obj = await public_object(object_id)
    if obj.public_access != 'download':
        raise HTTPException(403, 'Download is disabled for this share')
    return await objects.content(request,obj)


@router.head('/public/{object_id}/preview/content', include_in_schema=False)
@router.get('/public/{object_id}/preview/content', include_in_schema=False)
async def public_content(object_id: UUID, request: Request):
    return await inline_content(request,await public_object(object_id))


@router.head('/shared/{object_id}', include_in_schema=False)
@router.get('/shared/{object_id}', include_in_schema=False)
async def shared_file(object_id: UUID, request: Request, token: str = Query(...,max_length=4096)):
    obj,mode = await resolve_link(request,object_id,token)
    return await objects.content(request,obj) if mode=='download' else spa(request)


@router.head('/shared/{object_id}/content', include_in_schema=False)
@router.get('/shared/{object_id}/content', include_in_schema=False)
async def shared_content(object_id: UUID, request: Request, token: str = Query(...,max_length=4096)):
    obj,mode = await resolve_link(request,object_id,token)
    if mode!='preview': raise HTTPException(403,'This link is scoped to downloads')
    return await inline_content(request,obj)


@router.get('/theme-init.js', include_in_schema=False)
async def theme_script():
    path = DIST / 'theme-init.js'
    if not path.is_file(): raise HTTPException(404)
    return FileResponse(path,media_type='application/javascript')


@router.get('/brand-mark.svg', include_in_schema=False)
async def brand_mark():
    path = DIST / 'brand-mark.svg'
    if not path.is_file(): raise HTTPException(404)
    return FileResponse(path, media_type='image/svg+xml')


@router.get('/{path:path}', include_in_schema=False)
async def frontend(path: str, request: Request):
    if path.startswith(('api/','assets/','static/')) or '.' in path.rsplit('/',1)[-1]:
        raise HTTPException(404)
    return spa(request)
