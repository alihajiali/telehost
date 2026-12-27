from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from tortoise.expressions import F

from app.api.objects import metadata
from app.models import StoredObject, User
from app.schemas import PresignRequest, PresignedURL
from app.security import current_user
from app.sharing import create_link

router = APIRouter(prefix='/api/v1/objects', tags=['Sharing'])


@router.post('/{object_id}/presign', response_model=PresignedURL)
async def presign(object_id: UUID, body: PresignRequest, request: Request, response: Response,
                  user: User = Depends(current_user)):
    obj = await metadata(object_id, user)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return await create_link(obj, user, request.app.state.settings, body)


@router.post('/{object_id}/presign/revoke', status_code=204)
async def revoke(object_id: UUID, user: User = Depends(current_user)):
    await metadata(object_id, user)
    await StoredObject.filter(id=object_id, owner_id=user.id).update(share_version=F('share_version') + 1)
    return Response(status_code=204, headers={'Cache-Control': 'no-store'})
