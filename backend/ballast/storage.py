"""Document storage abstraction (local volume implementation; swap for S3/GCS in production)."""

import asyncio
import hashlib
import uuid
from pathlib import Path

from ballast.config import get_settings


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not str(path).startswith(str(self.root)):  # path traversal guard
            raise ValueError("Invalid storage key")
        return path

    async def put(self, tenant_id: uuid.UUID, data: bytes, suffix: str = "") -> tuple[str, str]:
        key = f"{tenant_id}/{uuid.uuid4().hex}{suffix}"
        path = self._path(key)

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        await asyncio.to_thread(_write)
        return key, hashlib.sha256(data).hexdigest()

    async def get(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)


def get_storage() -> LocalStorage:
    return LocalStorage(get_settings().storage_dir)
