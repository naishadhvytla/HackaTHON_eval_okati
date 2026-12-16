"""Reading a public GitHub repository: its README and file tree only (BD-15, FR-04(d), FR-06).

A fake transport answers every request, so no test contacts GitHub.
"""

import asyncio
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.intake.github import (
    API_URL,
    MAX_README_BYTES,
    MAX_TREE_ENTRIES,
    InvalidRepositoryUrlError,
    RepositoryRef,
    account_of,
    github_client,
    parse_repository_url,
    read_repository,
)
from app.package.builder import Repository

REF = RepositoryRef("asha-codes", "campus-queue")
REPO = "/repos/asha-codes/campus-queue"
PUBLIC = {"private": False, "default_branch": "main"}
TOKEN = "a-made-up-token"  # noqa: S105

type Answer = httpx.Response | Exception | list[httpx.Response | Exception]


def tree(*paths: str, truncated: bool = False) -> httpx.Response:
    entries = [{"path": path, "type": "blob", "mode": "100644"} for path in paths]
    entries.append({"path": "src", "type": "tree", "mode": "040000"})
    return httpx.Response(200, json={"tree": entries, "truncated": truncated})


class FakeGitHub:
    """Answers by path. A list gives one answer per request, and repeats the last."""

    def __init__(self, **answers: Answer) -> None:
        self.answers: dict[str, Answer] = {
            REPO: answers.get("repo", httpx.Response(200, json=PUBLIC)),
            f"{REPO}/readme": answers.get("readme", httpx.Response(200, content=b"# Setup")),
            f"{REPO}/git/trees/main": answers.get("tree", tree("src/app.py", "README.md")),
            "/repositories/7": answers.get("moved", httpx.Response(404)),
        }
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers[request.url.path]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        # A response object can be read only once, so every request gets a copy.
        return httpx.Response(answer.status_code, headers=answer.headers, content=answer.content)


async def read(fake: FakeGitHub, token: str | None = None) -> Repository:
    async def no_wait(_: float) -> None:
        return None

    secret = SecretStr(token) if token else None
    async with github_client(secret, transport=httpx.MockTransport(fake)) as client:
        return await read_repository(client, REF, sleep=no_wait)


# ---------------------------------------------------------------- the URL a team types in
@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/asha-codes/campus-queue",
        "https://github.com/asha-codes/campus-queue/",
        "https://github.com/asha-codes/campus-queue.git",
        "https://GitHub.com/asha-codes/campus-queue",
        "https://www.github.com/asha-codes/campus-queue",
        "  https://github.com/asha-codes/campus-queue  ",
    ],
)
def test_a_repository_url_is_understood(url: str) -> None:
    assert parse_repository_url(url) == REF


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://github.com/a/b",  # not HTTPS
        "https://github.com/a",
        "https://github.com/a/b/tree/main",
        "https://github.com/a/b?tab=readme",
        "https://github.com/a/b#readme",
        "https://github.com.evil.test/a/b",
        "https://evil.test/github.com/a/b",
        "https://user:pw@github.com/a/b",
        "https://github.com:8443/a/b",
        "https://github.com/a/..",
        "https://github.com/a/.git",
        "https://github.com/-a/b",
        "https://github.com/a/b%2f..%2fc",
        "https://github.com/" + "a" * 40 + "/b",
        "https://gitlab.com/a/b",
        "https://[bad/a/b",
    ],
)
def test_anything_else_is_refused(url: str) -> None:
    with pytest.raises(InvalidRepositoryUrlError):
        parse_repository_url(url)


# ---------------------------------------------------------------- the normal case
async def test_the_readme_and_the_sorted_file_tree_are_read() -> None:
    fake = FakeGitHub(tree=tree("src/app.py", "README.md"))
    assert await read(fake) == Repository(readme="# Setup", file_tree=("README.md", "src/app.py"))
    assert [r.url.path for r in fake.requests] == [REPO, f"{REPO}/readme", f"{REPO}/git/trees/main"]
    assert all(r.method == "GET" for r in fake.requests)
    assert fake.requests[2].url.params["recursive"] == "1"


async def test_requests_are_anonymous_unless_a_token_is_set() -> None:
    anonymous, signed = FakeGitHub(), FakeGitHub()
    await read(anonymous)
    await read(signed, token=TOKEN)
    assert "Authorization" not in anonymous.requests[0].headers
    assert signed.requests[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert signed.requests[0].headers["X-GitHub-Api-Version"] == "2026-03-10"
    assert signed.requests[0].headers["User-Agent"] == "dual-lens"


async def test_a_repository_without_a_readme_is_not_a_problem() -> None:
    result = await read(FakeGitHub(readme=httpx.Response(404)))
    assert result == Repository(readme="", file_tree=("README.md", "src/app.py"))


async def test_a_readme_in_another_encoding_is_read_as_well_as_possible() -> None:
    result = await read(FakeGitHub(readme=httpx.Response(200, content=b"caf\xe9")))
    assert result.readme == f"caf{chr(0xFFFD)}"


# ---------------------------------------------------------------- what a judge has to be told
@pytest.mark.parametrize(
    ("answers", "problem"),
    [
        ({"repo": httpx.Response(404)}, "NOT_FOUND"),
        ({"repo": httpx.Response(451)}, "UNAVAILABLE"),
        ({"repo": httpx.Response(403)}, "UNAVAILABLE"),  # GitHub has blocked the repository
        ({"repo": httpx.Response(403, headers={"x-ratelimit-remaining": "0"})}, "RATE_LIMITED"),
        ({"repo": httpx.Response(403, headers={"retry-after": "60"})}, "RATE_LIMITED"),
        ({"repo": httpx.Response(429)}, "RATE_LIMITED"),
        ({"repo": httpx.Response(200, content=b"not json")}, "UNAVAILABLE"),
        ({"repo": httpx.Response(200, json={"private": False})}, "UNAVAILABLE"),
        ({"repo": httpx.Response(200, json=[])}, "UNAVAILABLE"),
        ({"repo": httpx.ConnectError("no network")}, "UNAVAILABLE"),
    ],
)
async def test_a_repository_that_cannot_be_read_names_the_problem(
    answers: dict[str, Any], problem: str
) -> None:
    assert await read(FakeGitHub(**answers)) == Repository(problem=problem)


async def test_a_private_repository_is_never_read_even_if_our_token_could() -> None:
    fake = FakeGitHub(repo=httpx.Response(200, json=PUBLIC | {"private": True}))
    assert await read(fake, token=TOKEN) == Repository(problem="NOT_FOUND")
    assert len(fake.requests) == 1


async def test_what_was_read_is_kept_when_the_rest_fails() -> None:
    result = await read(FakeGitHub(tree=httpx.Response(429)))
    assert result == Repository(readme="# Setup", problem="RATE_LIMITED")
    result = await read(FakeGitHub(readme=httpx.Response(429)))
    assert result == Repository(file_tree=("README.md", "src/app.py"), problem="RATE_LIMITED")


async def test_an_empty_repository_is_reported() -> None:
    fake = FakeGitHub(readme=httpx.Response(404), tree=httpx.Response(409))
    assert await read(fake) == Repository(problem="EMPTY")


# ---------------------------------------------------------------- retries
@pytest.mark.parametrize("failure", [httpx.Response(502), httpx.ReadTimeout("slow")])
async def test_a_brief_problem_is_tried_again(failure: httpx.Response | Exception) -> None:
    fake = FakeGitHub(repo=[failure, failure, httpx.Response(200, json=PUBLIC)])
    assert (await read(fake)).problem is None


async def test_it_gives_up_after_three_tries() -> None:
    fake = FakeGitHub(repo=httpx.Response(503))
    assert (await read(fake)).problem == "UNAVAILABLE"
    assert len(fake.requests) == 3


# ---------------------------------------------------------------- redirects
def moved(location: str) -> httpx.Response:
    return httpx.Response(301, headers={"Location": location})


async def test_a_renamed_repository_is_followed_inside_the_api() -> None:
    fake = FakeGitHub(
        repo=moved(f"{API_URL}/repositories/7"), moved=httpx.Response(200, json=PUBLIC)
    )
    assert (await read(fake)).readme == "# Setup"


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.test/repositories/7",
        "http://api.github.com/repositories/7",
        "https://api.github.com:8443/repositories/7",
        "http://169.254.169.254/latest/meta-data",
        "",
        "https://[bad",
        "https://api.github.com:port/x",
    ],
)
async def test_a_redirect_to_anywhere_else_is_refused(location: str) -> None:
    fake = FakeGitHub(repo=moved(location))
    assert await read(fake, token=TOKEN) == Repository(problem="UNAVAILABLE")
    assert {r.url.host for r in fake.requests} == {"api.github.com"}


async def test_an_endless_redirect_stops() -> None:
    fake = FakeGitHub(repo=moved(f"{API_URL}{REPO}"))
    assert (await read(fake)).problem == "UNAVAILABLE"
    assert len(fake.requests) <= 4


# ---------------------------------------------------------------- size limits
async def test_a_huge_readme_is_not_downloaded_completely() -> None:
    at_limit = httpx.Response(200, content=b"a" * MAX_README_BYTES)
    assert (await read(FakeGitHub(readme=at_limit))).problem is None
    over = httpx.Response(200, content=b"a" * (MAX_README_BYTES + 1))
    result = await read(FakeGitHub(readme=over))
    assert result == Repository(file_tree=("README.md", "src/app.py"), problem="TOO_LARGE")


@pytest.mark.parametrize("truncated", [True, False])
async def test_a_long_file_list_is_cut_and_says_so(truncated: bool) -> None:
    paths = [f"f{n:05}.py" for n in range(MAX_TREE_ENTRIES + (0 if truncated else 1))]
    result = await read(FakeGitHub(tree=tree(*paths, truncated=truncated)))
    assert result.problem is None
    assert len(result.file_tree) == MAX_TREE_ENTRIES + 1
    assert result.file_tree[-1] == "(more files are not listed)"


@pytest.mark.parametrize(
    "body", [{"tree": "nonsense"}, {"tree": [{"type": "blob"}]}, {"truncated": False}, []]
)
async def test_a_malformed_file_list_is_a_problem_not_a_crash(body: object) -> None:
    result = await read(FakeGitHub(tree=httpx.Response(200, json=body)))
    assert result == Repository(readme="# Setup", problem="UNAVAILABLE")


async def test_a_server_that_never_finishes_is_given_up() -> None:
    # The limit for one request does not stop a server that keeps sending a few bytes.
    async def never(_: httpx.Request) -> httpx.Response:
        await asyncio.Event().wait()
        raise AssertionError

    async with github_client(None, transport=httpx.MockTransport(never)) as client:
        async with asyncio.timeout(2):  # without the limit, this test fails instead of hanging
            result = await read_repository(client, REF, time_limit=0.01)
    assert result == Repository(problem="UNAVAILABLE")


async def test_a_refused_token_is_named_so_that_it_can_be_replaced() -> None:
    assert (await read(FakeGitHub(repo=httpx.Response(401)), TOKEN)).problem == "TOKEN_REFUSED"


@pytest.mark.parametrize(
    ("url", "account"),
    [
        ("https://github.com/asha-codes/campus-queue", "asha-codes"),
        ("https://github.com/asha-codes", "asha-codes"),
        ("github.com/asha-codes/campus-queue", "asha-codes"),
        ("http://www.github.com/asha-codes?tab=repositories", "asha-codes"),
        ("https://gist.github.com/asha-codes/1", "asha-codes"),
        ("https://github.com/asha_codes", None),  # GitHub has no such account
        ("https://example.test/github.com", None),
        ("", None),
        (None, None),
    ],
)
def test_the_account_is_known_however_the_address_is_written(
    url: str | None, account: str | None
) -> None:
    assert account_of(url) == account
