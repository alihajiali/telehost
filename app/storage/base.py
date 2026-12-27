from __future__ import annotations

from dataclasses import dataclass
from typing import BinaryIO, Optional, Protocol


class StorageError(Exception):
    pass


@dataclass(frozen=True)
class RemoteObject:
    file_id: str
    message_id: int
    message_ids: tuple[int, ...] = ()
    chat_id: Optional[str] = None


class StorageBackend(Protocol):
    name: str
    async def upload(self, file: BinaryIO, filename: str, content_type: str) -> RemoteObject: ...
    async def download(self, remote_id: str, target: BinaryIO, limit: int) -> None: ...
    async def delete(self, message_id: int) -> None: ...
