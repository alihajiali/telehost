from __future__ import annotations

from datetime import datetime
from uuid import UUID
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, SecretStr


class ObjectInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    bucket_id: UUID
    visibility: Literal['private', 'public']
    public_access: Literal['download', 'preview']
    public_url: Optional[str]
    deleting: bool
    starred: bool
    trashed_at: Optional[datetime]
    opened_at: Optional[datetime]
    key: str
    filename: str
    content_type: str
    size: int
    sha256: str
    download_url: str
    created_at: datetime


class DownloadRequest(BaseModel):
    url: str


class BucketCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=3, max_length=63, pattern=r'^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$')


class BucketInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    created_at: datetime


class VisibilityUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    visibility: Literal['private', 'public']
    public_access: Optional[Literal['download', 'preview']] = None


class ObjectRename(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=255)
    prefix: Optional[str] = Field(default=None, max_length=698)
    bucket_id: Optional[UUID] = None


class StarUpdate(BaseModel):
    starred: bool


class TrashUpdate(BaseModel):
    trashed: bool


class OfficeChange(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: str = Field(max_length=100)
    id: str = Field(max_length=16)
    text: str = Field(max_length=50_000)


class OfficeCopy(BaseModel):
    model_config = ConfigDict(extra='forbid')
    changes: list[OfficeChange] = Field(min_length=1, max_length=500)


class OfficeCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['word', 'sheet', 'slides']
    bucket_id: UUID
    prefix: str = Field(default='', max_length=698)


class FolderCreate(BaseModel):
    prefix: str = Field(min_length=1, max_length=698)


class FolderRename(FolderCreate):
    new_prefix: str = Field(min_length=1, max_length=698)


class PresignRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expires_in: int = Field(default=3600, ge=1, le=604800)
    mode: Literal['download', 'preview'] = 'download'


class PresignedURL(BaseModel):
    url: str
    expires_in: int
    expires_at: datetime
    mode: Literal['download', 'preview']
    method: Literal['GET'] = 'GET'


class LoginCredentials(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(min_length=3, max_length=64, pattern=r'^[a-zA-Z0-9_]+$')
    password: SecretStr = Field(min_length=1, max_length=128)


class Registration(LoginCredentials):
    password: SecretStr = Field(min_length=12, max_length=128)


class UserInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    username: str
    status: str
    is_admin: bool
    created_at: datetime


class TokenInfo(BaseModel):
    access_token: str
    token_type: str = 'bearer'
    expires_in: int


class UserStatusUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: Literal['approved', 'rejected', 'suspended']
