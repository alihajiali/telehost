from __future__ import annotations

from datetime import datetime
from uuid import UUID
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, SecretStr


class ObjectInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    key: str
    filename: str
    content_type: str
    backend: str
    size: int
    sha256: str
    download_url: str
    created_at: datetime


class DownloadRequest(BaseModel):
    url: str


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
