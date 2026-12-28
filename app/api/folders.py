from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Response
from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction
from app.api.buckets import owned_bucket
from app.browsing import normalize_prefix
from app.models import Bucket, Folder, StoredObject, User
from app.schemas import FolderCreate, FolderRename
from app.security import current_user

router = APIRouter(prefix='/api/v1/buckets', tags=['Folders'])


@router.post('/{bucket_id}/folders', status_code=201)
async def create_folder(bucket_id: UUID, body: FolderCreate, user: User = Depends(current_user)):
    await owned_bucket(bucket_id, user)
    prefix = normalize_prefix(body.prefix)
    if not prefix or len(prefix)>698: raise HTTPException(422, 'Invalid prefix')
    try:
        folder = await Folder.create(owner_id=user.id, bucket_id=bucket_id, prefix=prefix)
    except IntegrityError:
        raise HTTPException(409, 'Folder already exists')
    return {'id': str(folder.id), 'prefix': folder.prefix}


@router.patch('/{bucket_id}/folders')
async def rename_folder(bucket_id: UUID, body: FolderRename, user: User = Depends(current_user)):
    await owned_bucket(bucket_id, user)
    old, new = normalize_prefix(body.prefix), normalize_prefix(body.new_prefix)
    if not old or not new or len(new)>698 or (new != old and new.startswith(old)):
        raise HTTPException(422, 'Invalid destination folder')
    if old == new: return {'prefix': new}
    async with in_transaction() as connection:
        await Bucket.filter(id=bucket_id, owner_id=user.id).using_db(connection).select_for_update().first()
        objects = await StoredObject.filter(bucket_id=bucket_id, owner_id=user.id, key__startswith=old, trashed_at=None).using_db(connection).select_for_update()
        folders = await Folder.filter(bucket_id=bucket_id, owner_id=user.id, prefix__startswith=old).using_db(connection)
        if not objects and not folders: raise HTTPException(404, 'Folder not found')
        if any(obj.deleting for obj in objects): raise HTTPException(409, 'Object deletion is pending')
        if (await StoredObject.filter(bucket_id=bucket_id, key__startswith=new).exclude(id__in=[o.id for o in objects]).using_db(connection).exists()
                or await Folder.filter(bucket_id=bucket_id, prefix__startswith=new).exclude(id__in=[f.id for f in folders]).using_db(connection).exists()):
            raise HTTPException(409, 'Destination folder already exists')
        if any(len(new + obj.key[len(old):]) > 700 for obj in objects): raise HTTPException(422, 'Object key is too long')
        if any(len(new + f.prefix[len(old):]) > 698 for f in folders): raise HTTPException(422, 'Folder path is too long')
        for obj in objects:
            obj.key = new + obj.key[len(old):]
            obj.share_version += 1
            await obj.save(using_db=connection, update_fields=['key', 'share_version'])
        for folder in folders:
            folder.prefix = new + folder.prefix[len(old):]
            await folder.save(using_db=connection, update_fields=['prefix'])
    return {'prefix': new}


@router.delete('/{bucket_id}/folders', status_code=204)
async def delete_folder(bucket_id: UUID, body: FolderCreate, user: User = Depends(current_user)):
    await owned_bucket(bucket_id, user)
    prefix = normalize_prefix(body.prefix)
    if not prefix or len(prefix)>698: raise HTTPException(422, 'Invalid prefix')
    async with in_transaction() as connection:
        await Bucket.filter(id=bucket_id, owner_id=user.id).using_db(connection).select_for_update().first()
        if await StoredObject.filter(bucket_id=bucket_id, key__startswith=prefix).using_db(connection).exists():
            raise HTTPException(409, 'Only empty folders can be deleted')
        await Folder.filter(owner_id=user.id, bucket_id=bucket_id, prefix__startswith=prefix).using_db(connection).delete()
    return Response(status_code=204)
