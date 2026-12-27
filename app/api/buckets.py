"""Owner-scoped logical buckets; no S3 protocol is implied."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.models import Bucket, StoredObject, User
from app.schemas import BucketCreate, BucketInfo, ObjectInfo
from app.security import current_user

router = APIRouter(prefix='/api/v1/buckets', tags=['Buckets'])


async def default_bucket(user: User) -> Bucket:
    bucket, _ = await Bucket.get_or_create(owner_id=user.id, name='default')
    return bucket


async def owned_bucket(bucket_id: UUID, user: User) -> Bucket:
    bucket = await Bucket.get_or_none(id=bucket_id, owner_id=user.id)
    if bucket is None:
        raise HTTPException(404, 'Bucket not found')
    return bucket


@router.get('', response_model=list[BucketInfo])
async def list_buckets(user: User = Depends(current_user)):
    await default_bucket(user)
    return await Bucket.filter(owner_id=user.id).order_by('name')


@router.post('', response_model=BucketInfo, status_code=201)
async def create_bucket(body: BucketCreate, user: User = Depends(current_user)):
    try:
        return await Bucket.create(owner_id=user.id, name=body.name)
    except IntegrityError:
        raise HTTPException(409, 'Bucket name already exists')


@router.get('/{bucket_id}', response_model=BucketInfo)
async def bucket_detail(bucket_id: UUID, user: User = Depends(current_user)):
    return await owned_bucket(bucket_id, user)


@router.get('/{bucket_id}/browse')
async def browse(bucket_id: UUID, prefix: str = Query('', max_length=700),
                 q: str = Query('', max_length=200), page: int = Query(1, ge=1),
                 user: User = Depends(current_user)):
    from app.browsing import browse_bucket
    bucket = await owned_bucket(bucket_id, user)
    result = await browse_bucket(bucket, user, prefix, q, page)
    return {
        'bucket': BucketInfo.model_validate(bucket), 'prefix': result['prefix'],
        'breadcrumbs': result['crumbs'], 'page': page, 'page_size': 25,
        'total_entries': result['total_entries'], 'total_files': result['total_files'],
        'total_size': result['total_size'],
        'folders': [entry['folder'] for entry in result['entries'] if entry['kind'] == 'folder'],
        'files': [ObjectInfo.model_validate(entry['file']) for entry in result['entries'] if entry['kind'] == 'file'],
    }


@router.patch('/{bucket_id}', response_model=BucketInfo)
async def rename_bucket(bucket_id: UUID, body: BucketCreate, user: User = Depends(current_user)):
    async with in_transaction() as connection:
        bucket = await Bucket.filter(id=bucket_id, owner_id=user.id).using_db(connection).select_for_update().first()
        if bucket is None:
            raise HTTPException(404, 'Bucket not found')
        if bucket.name == 'default':
            raise HTTPException(409, 'The default bucket cannot be renamed')
        bucket.name = body.name
        try:
            await bucket.save(using_db=connection, update_fields=['name'])
        except IntegrityError:
            raise HTTPException(409, 'Bucket name already exists')
    return bucket


@router.delete('/{bucket_id}', status_code=204)
async def delete_bucket(bucket_id: UUID, user: User = Depends(current_user)):
    async with in_transaction() as connection:
        bucket = await Bucket.filter(id=bucket_id, owner_id=user.id).using_db(connection).select_for_update().first()
        if bucket is None:
            raise HTTPException(404, 'Bucket not found')
        if bucket.name == 'default':
            raise HTTPException(409, 'The default bucket cannot be deleted')
        if await StoredObject.filter(bucket_id=bucket.id).using_db(connection).exists():
            raise HTTPException(409, 'Only empty buckets can be deleted')
        await bucket.delete(using_db=connection)
    return Response(status_code=204)
