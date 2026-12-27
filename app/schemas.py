from __future__ import annotations

from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict


class ObjectInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    key: str
    filename: str
    content_type: str
    size: int
    sha256: str
    download_url: str
    created_at: datetime


class DownloadRequest(BaseModel):
    url: str
