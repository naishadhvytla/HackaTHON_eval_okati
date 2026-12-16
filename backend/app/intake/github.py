"""Evidence from a public GitHub repository: its README and its list of files (BD-15, FR-06).

Only the official REST API is contacted, with GET requests. Code is never downloaded or run
(SEC-12). The address typed in by a team is used only to find the owner and the name, so it cannot
send a request anywhere else, and a redirect is followed only inside the API.

A repository that cannot be read, or only in part, comes back with a ``problem``, and a judge then
decides. A private repository counts as not found, even if the configured token could open it.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final
from urllib.parse import quote

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from app.package.builder import Repository

API_URL: Final = "https://api.github.com"
API_VERSION: Final = "2026-03-10"
MAX_README_BYTES: Final = 500_000
MAX_JSON_BYTES: Final = 8 * 1024 * 1024
MAX_TREE_ENTRIES: Final = 2_000
NOT_LISTED: Final = "(more files are not listed)"
TIMEOUT_SECONDS: Final = 15.0
TOTAL_SECONDS: Final = 90.0  # for all requests together

_JSON: Final = "application/vnd.github+json"
_RAW: Final = "application/vnd.github.raw+json"
_REPOSITORY_URL: Final = re.compile(
    r"https://(?:www\.)?github\.com/"
    r"([a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?)/([a-z0-9._-]{1,100})/?",
    re.IGNORECASE | re.ASCII,
)
_ACCOUNT_URL: Final = re.compile(
    r"(?:https?://)?(?:www\.|gist\.)?github\.com/([a-z0-9][a-z0-9-]{0,38})(?![\w-])",
    re.IGNORECASE | re.ASCII,
)
_WAITS: Final = (1.0, 3.0)  # seconds before the second and the third try
_MAX_REDIRECTS: Final = 2
_REDIRECTS: Final = frozenset({301, 302, 307, 308})
_OK: Final = 200
_UNAUTHORIZED: Final = 401  # our token is wrong or has expired
_FORBIDDEN: Final = 403
_NOT_FOUND: Final = 404
_CONFLICT: Final = 409  # the answer for a repository without any commit
_TOO_MANY_REQUESTS: Final = 429
_SERVER_ERROR: Final = 500

type Sleep = Callable[[float], Awaitable[None]]


class InvalidRepositoryUrlError(ValueError):
    """Not the HTTPS address of a GitHub repository (FR-04(d))."""


class _ProblemError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class RepositoryRef:
    """``owner`` often names a person, so it is also removed from the evidence."""

    owner: str
    name: str


class _Info(BaseModel):
    private: bool
    default_branch: str = Field(min_length=1, max_length=255)


class _Entry(BaseModel):
    path: str
    type: str


class _Tree(BaseModel):
    tree: list[_Entry]
    truncated: bool


def parse_repository_url(url: str) -> RepositoryRef:
    match = _REPOSITORY_URL.fullmatch(url.strip())
    name = match[2].removesuffix(".git") if match else ""
    if match is None or name in ("", ".", ".."):
        msg = "Enter the address of a GitHub repository, like https://github.com/owner/name."
        raise InvalidRepositoryUrlError(msg)
    return RepositoryRef(owner=match[1], name=name)


def account_of(url: str | None) -> str | None:
    """The account in a GitHub address. It is known even if the address is not a repository."""
    match = _ACCOUNT_URL.match((url or "").strip())
    return match[1] if match else None


def github_client(
    token: SecretStr | None, *, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    """A client for the API. Without a token GitHub allows only 60 requests an hour."""
    headers = {"User-Agent": "dual-lens", "X-GitHub-Api-Version": API_VERSION}
    if token is not None:
        headers["Authorization"] = f"Bearer {token.get_secret_value()}"
    return httpx.AsyncClient(
        headers=headers, timeout=TIMEOUT_SECONDS, follow_redirects=False, transport=transport
    )


def _inside_api(location: str) -> str:
    """Refuse a redirect to any other host: it would receive the token."""
    url = httpx.URL(location)
    if (url.scheme, url.host, url.port) != ("https", "api.github.com", None):
        raise _ProblemError("UNAVAILABLE")
    return str(url)


def _is_rate_limit(response: httpx.Response) -> bool:
    """GitHub also answers 403 for a repository it has blocked, so look at the headers."""
    if response.status_code == _TOO_MANY_REQUESTS:
        return True
    headers = response.headers
    return response.status_code == _FORBIDDEN and (
        headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers
    )


async def _fetch(
    client: httpx.AsyncClient, url: str, *, accept: str, limit: int
) -> tuple[int, bytes]:
    """One request, plus redirects. It stops reading as soon as the answer is too long."""
    for _ in range(_MAX_REDIRECTS + 1):
        async with client.stream("GET", url, headers={"Accept": accept}) as response:
            if response.status_code in _REDIRECTS:
                url = _inside_api(response.headers.get("Location", ""))
                continue
            if _is_rate_limit(response):
                raise _ProblemError("RATE_LIMITED")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > limit:
                    raise _ProblemError("TOO_LARGE")
            return response.status_code, bytes(body)
    raise _ProblemError("UNAVAILABLE")


@dataclass(frozen=True, slots=True)
class _Reader:
    client: httpx.AsyncClient
    base: str
    sleep: Sleep

    async def get(self, path: str, *, accept: str = _JSON, limit: int = MAX_JSON_BYTES) -> bytes:
        """The body of a 200 answer. Network and server errors are tried again."""
        for wait in (*_WAITS, None):
            try:
                status, body = await _fetch(
                    self.client, self.base + path, accept=accept, limit=limit
                )
            except (httpx.HTTPError, httpx.InvalidURL):
                status, body = _SERVER_ERROR, b""
            if status == _OK:
                return body
            if status < _SERVER_ERROR:
                codes = {
                    _NOT_FOUND: "NOT_FOUND",
                    _CONFLICT: "EMPTY",
                    _UNAUTHORIZED: "TOKEN_REFUSED",
                }
                raise _ProblemError(codes.get(status, "UNAVAILABLE"))
            if wait is not None:
                await self.sleep(wait)
        raise _ProblemError("UNAVAILABLE")

    async def default_branch(self) -> str:
        info = _understand(_Info, await self.get(""))
        if info.private:
            raise _ProblemError("NOT_FOUND")
        return info.default_branch

    async def readme(self) -> str:
        try:
            body = await self.get("/readme", accept=_RAW, limit=MAX_README_BYTES)
        except _ProblemError as exc:
            if exc.code == "NOT_FOUND":  # many repositories have none
                return ""
            raise
        return body.decode("utf-8", "replace")

    async def file_tree(self, branch: str) -> tuple[str, ...]:
        body = await self.get(f"/git/trees/{quote(branch, safe='')}?recursive=1")
        tree = _understand(_Tree, body)
        paths = sorted(entry.path for entry in tree.tree if entry.type == "blob")
        if tree.truncated or len(paths) > MAX_TREE_ENTRIES:
            return (*paths[:MAX_TREE_ENTRIES], NOT_LISTED)
        return tuple(paths)


def _understand[M: BaseModel](model: type[M], body: bytes) -> M:
    try:
        return model.model_validate_json(body)
    except ValidationError:
        raise _ProblemError("UNAVAILABLE") from None


async def read_repository(
    client: httpx.AsyncClient,
    ref: RepositoryRef,
    *,
    sleep: Sleep = asyncio.sleep,
    time_limit: float = TOTAL_SECONDS,
) -> Repository:
    """Read what can be read. The first problem met is reported, never raised."""
    try:
        async with asyncio.timeout(time_limit):
            return await _read(client, ref, sleep)
    except TimeoutError:
        return Repository(problem="UNAVAILABLE")


async def _read(client: httpx.AsyncClient, ref: RepositoryRef, sleep: Sleep) -> Repository:
    reader = _Reader(client, f"{API_URL}/repos/{ref.owner}/{ref.name}", sleep)
    try:
        branch = await reader.default_branch()
    except _ProblemError as exc:
        return Repository(problem=exc.code)
    problems: list[str] = []
    readme = ""
    file_tree: tuple[str, ...] = ()
    try:
        readme = await reader.readme()
    except _ProblemError as exc:
        problems.append(exc.code)
    try:
        file_tree = await reader.file_tree(branch)
    except _ProblemError as exc:
        problems.append(exc.code)
    return Repository(readme, file_tree, problems[0] if problems else None)
