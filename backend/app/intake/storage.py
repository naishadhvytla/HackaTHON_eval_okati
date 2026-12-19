"""Private storage for uploaded files, and short-lived links to them (SEC-04, FR-05).

``SupabaseStorage`` uses a private bucket. ``LocalStorage`` keeps the files in a folder that
nothing serves to the web, for development and tests.

"No such file" and "the storage does not work" are different answers: the first is a fact about a
submission, the second must never be held against a team. Supabase reports both with status 400,
so the code inside its answer decides. A bucket that does not exist is our own mistake.

A link cannot be cancelled, so it works for a few minutes only. It always downloads the file: a
browser must never show what a student uploaded as if it were our page.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Protocol
from urllib.parse import quote, urlsplit

import httpx
from pydantic import SecretStr

from app.config import ConfigurationError, Settings
from app.intake.limits import MAX_FILE_BYTES

_ID: Final = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_TOP: Final = "submissions"
_PATH: Final = re.compile(rf"{_TOP}/{_ID}/{_ID}")  # the submission, then the file
_NAME: Final = re.compile(_ID)
_PAGE: Final = 1000
_BUCKET: Final = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
_CODE: Final = re.compile(r"[A-Za-z]{1,60}")
_OK: Final = 200
_TIMEOUT_SECONDS: Final = 20.0

logger = logging.getLogger("dual_lens.storage")


class StorageError(Exception):
    """The storage cannot be used right now."""


@dataclass(frozen=True, slots=True)
class StoredFile:
    """A file in the storage, and since when. None if the storage did not say so clearly."""

    path: str
    created_at: datetime | None


class FileReader(Protocol):
    """All that the worker needs."""

    async def read(self, path: str) -> bytes | None:
        """The content, or None if there is no such file. StorageError if nobody can tell."""


class FileStorage(FileReader, Protocol):
    async def save(self, path: str, data: bytes) -> None: ...

    async def delete(self, paths: Sequence[str]) -> None:
        """Files that are already gone are no problem."""

    async def signed_url(self, path: str, *, name: str, seconds: int) -> str:
        """A link that downloads this one file under this name, for this long."""

    async def stored_files(self) -> list[StoredFile]:
        """Every file that this program could have written, for the daily clean-up."""

    async def aclose(self) -> None: ...


def _checked(path: str) -> str:
    """Paths come from this program, never from a user. This is a second line of defence."""
    if _PATH.fullmatch(path) is None:
        msg = "not a storage path"
        raise ValueError(msg)
    return path


# ---------------------------------------------------------------- a folder on this computer
@dataclass(frozen=True, slots=True, repr=False)
class SignedLinks:
    """Links to ``/files``. The key is new for each process, so a restart ends every link."""

    key: bytes = field(default_factory=lambda: secrets.token_bytes(32))

    def make(self, path: str, name: str, expires: float) -> str:
        payload = _encoded(json.dumps([path, name, expires]).encode())
        return f"{payload}.{self._signature(payload)}"

    def open(self, token: str, now: float) -> tuple[str, str] | None:
        """The path and the name of the file, or None if the link is wrong or too old."""
        payload, _, signature = token.partition(".")
        expected = self._signature(payload)
        if not hmac.compare_digest(signature.encode(), expected.encode()):
            return None
        path, name, expires = json.loads(base64.urlsafe_b64decode(payload + "=="))
        return (path, name) if now <= expires else None

    def _signature(self, payload: str) -> str:
        return _encoded(hmac.digest(self.key, payload.encode(), hashlib.sha256))


def _encoded(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


@dataclass(frozen=True, slots=True)
class LocalStorage:
    root: Path
    links: SignedLinks = field(default_factory=SignedLinks, compare=False)

    async def read(self, path: str) -> bytes | None:
        return await asyncio.to_thread(self._read, self.root / _checked(path))

    async def save(self, path: str, data: bytes) -> None:
        await asyncio.to_thread(self._save, self.root / _checked(path), data)

    async def delete(self, paths: Sequence[str]) -> None:
        for target in [self.root / _checked(path) for path in paths]:
            await asyncio.to_thread(target.unlink, missing_ok=True)

    async def signed_url(self, path: str, *, name: str, seconds: int) -> str:
        """Relative to the API, which serves these files itself."""
        return f"/files/{self.links.make(_checked(path), name, time.time() + seconds)}"

    async def stored_files(self) -> list[StoredFile]:
        return await asyncio.to_thread(self._stored_files)

    async def aclose(self) -> None:
        return None

    def _stored_files(self) -> list[StoredFile]:
        if not self.root.is_dir():
            raise StorageError
        found = []
        for target in self.root.glob(f"{_TOP}/*/*"):
            path = target.relative_to(self.root).as_posix()
            if _PATH.fullmatch(path) and target.is_file():
                made = datetime.fromtimestamp(target.stat().st_mtime, UTC)
                found.append(StoredFile(path, made))
        return found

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


# ---------------------------------------------------------------- Supabase Storage
@dataclass(frozen=True, slots=True)
class SupabaseStorage:
    client: httpx.AsyncClient = field(repr=False)  # its headers hold the secret key
    bucket: str

    async def read(self, path: str) -> bytes | None:
        target = f"object/authenticated/{self.bucket}/{_checked(path)}"
        status, body = await self._ask("GET", target)
        if status == _OK:
            return body
        if _code(body) == "NoSuchKey":
            return None
        raise _problem(status, body)

    async def save(self, path: str, data: bytes) -> None:
        target = f"object/{self.bucket}/{_checked(path)}"
        # The type keeps a browser from opening the file, and nothing is ever replaced.
        headers = {"Content-Type": "application/octet-stream", "x-upsert": "false"}
        await self._do("POST", target, content=data, headers=headers)

    async def delete(self, paths: Sequence[str]) -> None:
        prefixes = [_checked(path) for path in paths]
        if prefixes:
            await self._do("DELETE", f"object/{self.bucket}", json={"prefixes": prefixes})

    async def signed_url(self, path: str, *, name: str, seconds: int) -> str:
        target = f"object/sign/{self.bucket}/{_checked(path)}"
        answer = _json(await self._do("POST", target, json={"expiresIn": seconds}))
        link = answer.get("signedURL")
        if not isinstance(link, str) or not link.startswith("/object/sign/"):
            raise StorageError
        base = str(self.client.base_url).rstrip("/")
        return f"{base}{link}&download={quote(name, safe='')}"

    async def stored_files(self) -> list[StoredFile]:
        """Two levels: the folders of the submissions, then their files."""
        found = []
        for folder in await self._list(_TOP):
            if _NAME.fullmatch(folder.get("name", "")):
                prefix = f"{_TOP}/{folder['name']}"
                found += [
                    StoredFile(f"{prefix}/{entry['name']}", _time(entry.get("created_at")))
                    for entry in await self._list(prefix)
                    if _PATH.fullmatch(f"{prefix}/{entry.get('name', '')}")
                ]
        return found

    async def aclose(self) -> None:
        await self.client.aclose()

    async def _list(self, prefix: str) -> list[dict[str, Any]]:
        """One level, page by page. Folders and files alike have a name."""
        entries: list[dict[str, Any]] = []
        while True:
            body = {
                "prefix": prefix,
                "limit": _PAGE,
                "offset": len(entries),
                "sortBy": {"column": "name", "order": "asc"},
            }
            page = _entries(await self._do("POST", f"object/list/{self.bucket}", json=body))
            entries += page
            if len(page) < _PAGE:
                return entries

    async def _do(self, method: str, target: str, **options: Any) -> bytes:
        status, body = await self._ask(method, target, **options)
        if status != _OK:
            raise _problem(status, body)
        return body

    async def _ask(self, method: str, target: str, **options: Any) -> tuple[int, bytes]:
        body = bytearray()
        try:
            async with self.client.stream(method, target, **options) as response:
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_FILE_BYTES:
                        raise StorageError
        except httpx.HTTPError as exc:
            logger.warning("the storage cannot be reached: %s", type(exc).__name__)
            raise StorageError from None
        return response.status_code, bytes(body)


def _json(body: bytes) -> dict[str, Any]:
    try:
        answer = json.loads(body)
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def _entries(body: bytes) -> list[dict[str, Any]]:
    try:
        answer = json.loads(body)
    except ValueError:
        raise StorageError from None
    if not isinstance(answer, list) or not all(
        isinstance(one, dict) and isinstance(one.get("name"), str) for one in answer
    ):
        raise StorageError
    return answer


def _time(value: object) -> datetime | None:
    """Only a time with its zone counts: a wrong guess could delete a file too early."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def _code(body: bytes) -> str:
    code = _json(body).get("code")
    return code if isinstance(code, str) and _CODE.fullmatch(code) else "no code"


def _problem(status: int, body: bytes) -> StorageError:
    logger.warning("the storage answered %s, %s", status, _code(body))
    return StorageError()


def supabase_storage(
    url: str, key: SecretStr, bucket: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> SupabaseStorage:
    """Secret keys go into the ``apikey`` header. They are not tokens for ``Authorization``."""
    client = httpx.AsyncClient(
        base_url=f"{url}/storage/v1/",
        headers={"apikey": key.get_secret_value()},
        timeout=_TIMEOUT_SECONDS,
        follow_redirects=False,
        transport=transport,
    )
    return SupabaseStorage(client, bucket)


# ---------------------------------------------------------------- which one is used
def open_storage(settings: Settings) -> LocalStorage | SupabaseStorage:
    """Supabase if it is set up, otherwise the local folder. Production accepts only Supabase."""
    if settings.supabase_url is not None:
        return _configured_supabase(settings, settings.supabase_url)
    if settings.app_env == "production":
        msg = "production needs SUPABASE_URL: files on one server would be lost with it"
        raise ConfigurationError(msg)
    folder = settings.storage_dir
    # With a wrong folder, every job would wait for it and end without a score.
    if folder is None or not folder.is_dir():
        msg = "STORAGE_DIR must name an existing private folder for uploaded files"
        raise ConfigurationError(msg)
    return LocalStorage(folder)


def _configured_supabase(settings: Settings, url: str) -> SupabaseStorage:
    parts = urlsplit(url)
    if parts.scheme != "https" or url.rstrip("/") != f"https://{parts.hostname}":
        msg = "SUPABASE_URL must look like https://project.supabase.co"
        raise ConfigurationError(msg)
    key = settings.supabase_secret_key
    if key is None or not key.get_secret_value().startswith("sb_secret_"):
        msg = "SUPABASE_SECRET_KEY must be a secret key, which starts with sb_secret_"
        raise ConfigurationError(msg)
    if _BUCKET.fullmatch(settings.supabase_storage_bucket) is None:
        msg = "SUPABASE_STORAGE_BUCKET must be a simple name, such as submissions"
        raise ConfigurationError(msg)
    return supabase_storage(url.rstrip("/"), key, settings.supabase_storage_bucket)
