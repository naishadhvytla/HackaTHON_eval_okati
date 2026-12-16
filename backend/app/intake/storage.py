"""Private storage for uploaded files (SEC-04, FR-05).

``LocalStorage`` keeps them in a folder that nothing serves to the web. It is for development and
tests; the adapter for Supabase Storage comes with the API (slice 4.8).

"No such file" and "the storage does not work" are different answers: the first is a fact about a
submission, the second must never be held against a team.
"""

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol

from app.config import ConfigurationError

_ID: Final = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_PATH: Final = re.compile(rf"submissions/{_ID}/{_ID}")  # the submission, then the file


class StorageError(Exception):
    """The storage cannot be used right now."""


class FileStorage(Protocol):
    async def read(self, path: str) -> bytes | None:
        """The content, or None if there is no such file. StorageError if nobody can tell."""


@dataclass(frozen=True, slots=True)
class LocalStorage:
    root: Path

    async def read(self, path: str) -> bytes | None:
        return await asyncio.to_thread(self._read, self._locate(path))

    async def save(self, path: str, data: bytes) -> None:
        await asyncio.to_thread(self._save, self._locate(path), data)

    def _locate(self, path: str) -> Path:
        """Paths come from this program, never from a user. This is a second line of defence."""
        if _PATH.fullmatch(path) is None:
            msg = "not a storage path"
            raise ValueError(msg)
        return self.root / path

    def _read(self, target: Path) -> bytes | None:
        try:
            return target.read_bytes()
        except FileNotFoundError:
            if self.root.is_dir():
                return None
            raise StorageError from None
        except OSError:
            raise StorageError from None

    def _save(self, target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def open_storage(folder: Path | None) -> LocalStorage:
    """The folder must exist. With a wrong one, every job would wait for it and end unscored."""
    if folder is None or not folder.is_dir():
        msg = "STORAGE_DIR must name an existing private folder for uploaded files"
        raise ConfigurationError(msg)
    return LocalStorage(folder)
