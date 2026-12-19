"""Private storage for uploaded files, and links that soon stop working (SEC-04, FR-05)."""

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.config import ConfigurationError
from app.intake.limits import MAX_FILE_BYTES
from app.intake.storage import (
    LocalStorage,
    StorageError,
    SupabaseStorage,
    open_storage,
    supabase_storage,
)
from tests.support.api import LIVE, settings

PATH = "submissions/0f8fad5b-d9cb-469f-a165-70867728950e/7c9e6679-7425-40de-944b-e07fc1f90ae7"


async def test_a_saved_file_comes_back_unchanged(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.save(PATH, b"\x00data")
    assert await storage.read(PATH) == b"\x00data"


async def test_a_file_that_does_not_exist_is_none(tmp_path: Path) -> None:
    assert await LocalStorage(tmp_path).read(PATH) is None


async def test_a_missing_folder_is_a_problem_not_a_missing_file(tmp_path: Path) -> None:
    """Otherwise one wrong setting would make every submission look empty."""
    with pytest.raises(StorageError):
        await LocalStorage(tmp_path / "nowhere").read(PATH)


async def test_a_file_that_cannot_be_read_is_a_problem(tmp_path: Path) -> None:
    (tmp_path / PATH).mkdir(parents=True)
    with pytest.raises(StorageError):
        await LocalStorage(tmp_path).read(PATH)


@pytest.mark.parametrize(
    "path",
    [
        "../secret",
        "/etc/passwd",
        "C:/secret",
        "\\\\secret",
        "..\\\\secret",
        "nul",
        f"{PATH}/../../../secret",
        f"{PATH}:stream",
        f"{PATH}\\n",
        PATH.upper(),
        "",
    ],
)
async def test_a_path_cannot_leave_the_folder(tmp_path: Path, path: str) -> None:
    root = tmp_path / "storage"
    root.mkdir()
    (tmp_path / "secret").write_bytes(b"secret")
    storage = LocalStorage(root)
    with pytest.raises(ValueError, match="storage path"):
        await storage.read(path)
    with pytest.raises(ValueError, match="storage path"):
        await storage.save(path, b"x")


async def test_a_file_can_be_deleted_twice(tmp_path: Path) -> None:
    """The daily deletion runs again if it was interrupted (SEC-10)."""
    storage = LocalStorage(tmp_path)
    await storage.save(PATH, b"data")
    await storage.delete([PATH])
    await storage.delete([PATH])
    assert await storage.read(PATH) is None


# ---------------------------------------------------------------- links to a file
async def test_a_link_opens_one_file_for_a_short_time(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    link = await storage.signed_url(PATH, name="Our report.pdf", seconds=300)
    token = link.removeprefix("/files/")
    now = time.time()
    assert storage.links.open(token, now) == (PATH, "Our report.pdf")
    assert storage.links.open(token, now + 299) is not None
    assert storage.links.open(token, now + 301) is None


async def test_a_link_cannot_be_changed_or_made_by_anyone_else(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    link = await storage.signed_url(PATH, name="a.pdf", seconds=300)
    token, now = link.removeprefix("/files/"), time.time()
    payload, _, signature = token.partition(".")
    other = LocalStorage(tmp_path)
    forged = [
        payload[:-2] + "AA." + signature,
        f"{payload}.{signature[:-2]}AA",
        payload,
        f"{payload}.",
        "." + signature,
        "",
        "ä.ä",
        (await other.signed_url(PATH, name="a.pdf", seconds=300)).removeprefix("/files/"),
    ]
    assert [storage.links.open(wrong, now) for wrong in forged] == [None] * len(forged)


# ---------------------------------------------------------------- Supabase Storage
URL = "https://project.supabase.example"
KEY = "sb_secret_made_up"


class FakeSupabase:
    """Answers like the storage service. It reports most errors with status 400."""

    def __init__(self, answer: httpx.Response | Exception) -> None:
        self.answer = answer
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def supabase(answer: httpx.Response | Exception) -> tuple[SupabaseStorage, FakeSupabase]:
    fake = FakeSupabase(answer)
    storage = supabase_storage(
        URL, SecretStr(KEY), "submissions", transport=httpx.MockTransport(fake)
    )
    return storage, fake


def refused(code: str, status: int = 400) -> httpx.Response:
    return httpx.Response(status, json={"statusCode": "404", "error": "x", "code": code})


async def test_a_file_is_read_from_the_private_bucket() -> None:
    storage, fake = supabase(httpx.Response(200, content=b"data"))
    assert await storage.read(PATH) == b"data"
    (request,) = fake.requests
    assert str(request.url) == f"{URL}/storage/v1/object/authenticated/submissions/{PATH}"
    assert request.headers["apikey"] == KEY
    assert "authorization" not in request.headers  # the new keys are not bearer tokens


@pytest.mark.parametrize("status", [400, 404])
async def test_only_a_missing_file_is_called_missing(status: int) -> None:
    storage, _ = supabase(refused("NoSuchKey", status))
    assert await storage.read(PATH) is None


@pytest.mark.parametrize(
    "answer",
    [
        refused("NoSuchBucket"),  # a wrong setting must not make every file look missing
        refused("InvalidJWT", 403),
        httpx.Response(400, content=b"not json"),
        httpx.Response(400, json=["NoSuchKey"]),
        httpx.Response(404, content=b"<html>some proxy</html>"),
        httpx.Response(500),
        httpx.Response(302, headers={"location": "https://evil.example"}),
        httpx.ConnectError(f"{KEY} in an error"),
        httpx.ReadTimeout("slow"),
        httpx.Response(200, content=b"x" * (MAX_FILE_BYTES + 1)),  # not a file we ever stored
    ],
)
async def test_anything_else_means_that_the_storage_does_not_work(
    answer: httpx.Response | Exception,
) -> None:
    storage, fake = supabase(answer)
    with pytest.raises(StorageError) as caught:
        await storage.read(PATH)
    assert KEY not in str(caught.value)
    assert len(fake.requests) == 1


async def test_a_file_is_stored_so_that_no_browser_opens_it() -> None:
    storage, fake = supabase(httpx.Response(200, json={"Key": "k"}))
    await storage.save(PATH, b"data")
    (request,) = fake.requests
    assert (request.method, request.content) == ("POST", b"data")
    assert str(request.url) == f"{URL}/storage/v1/object/submissions/{PATH}"
    assert request.headers["content-type"] == "application/octet-stream"
    assert request.headers["x-upsert"] == "false"  # a stored file is never replaced


async def test_files_are_deleted_together() -> None:
    storage, fake = supabase(httpx.Response(200, json=[]))
    await storage.delete([PATH, PATH])
    await storage.delete([])
    (request,) = fake.requests
    assert request.method == "DELETE"
    assert str(request.url) == f"{URL}/storage/v1/object/submissions"
    assert json.loads(request.content) == {"prefixes": [PATH, PATH]}


async def test_a_link_from_supabase_is_short_lived_and_downloads_the_file() -> None:
    answer = httpx.Response(200, json={"signedURL": f"/object/sign/submissions/{PATH}?token=t"})
    storage, fake = supabase(answer)
    link = await storage.signed_url(PATH, name="Our report & more.pdf", seconds=300)
    assert link == (
        f"{URL}/storage/v1/object/sign/submissions/{PATH}?token=t"
        "&download=Our%20report%20%26%20more.pdf"
    )
    assert json.loads(fake.requests[0].content) == {"expiresIn": 300}


@pytest.mark.parametrize(
    "body",
    [{}, {"signedURL": None}, {"signedURL": "https://evil.example/object/sign/x"}, [], "text"],
)
async def test_a_strange_link_is_never_passed_on(body: object) -> None:
    storage, _ = supabase(httpx.Response(200, json=body))
    with pytest.raises(StorageError):
        await storage.signed_url(PATH, name="a.pdf", seconds=300)


@pytest.mark.parametrize("answer", [refused("NoSuchBucket"), httpx.ConnectError("x")])
async def test_saving_deleting_and_linking_report_a_failure(
    answer: httpx.Response | Exception,
) -> None:
    storage, _ = supabase(answer)
    for attempt in (
        storage.save(PATH, b"x"),
        storage.delete([PATH]),
        storage.signed_url(PATH, name="a", seconds=1),
    ):
        with pytest.raises(StorageError):
            await attempt


async def test_supabase_gets_no_path_that_we_did_not_write() -> None:
    storage, fake = supabase(httpx.Response(200))
    for attempt in (
        storage.read("../other-bucket/x"),
        storage.save("x", b""),
        storage.delete(["x"]),
        storage.signed_url("x", name="a", seconds=1),
    ):
        with pytest.raises(ValueError, match="storage path"):
            await attempt
    assert fake.requests == []


# ---------------------------------------------------------------- which storage is used
SUPABASE: dict[str, Any] = {"supabase_url": URL, "supabase_secret_key": SecretStr(KEY)}


async def test_the_settings_decide_which_storage_is_used(tmp_path: Path) -> None:
    local = open_storage(settings(storage_dir=tmp_path))
    assert isinstance(local, LocalStorage)
    remote = open_storage(settings(storage_dir=tmp_path, **SUPABASE))
    assert isinstance(remote, SupabaseStorage)
    assert KEY not in repr(remote)
    for storage in (local, remote):
        await storage.aclose()


@pytest.mark.parametrize(
    ("values", "name"),
    [
        ({}, "STORAGE_DIR"),
        ({"storage_dir": Path("no such folder")}, "STORAGE_DIR"),
        ({**LIVE, "app_env": "production", "storage_dir": Path()}, "SUPABASE_URL"),
        ({"supabase_url": URL}, "SUPABASE_SECRET_KEY"),
        # The publishable key and the old keys are not secret keys.
        ({**SUPABASE, "supabase_secret_key": SecretStr("sb_publishable_x")}, "SUPABASE_SECRET_KEY"),
        ({**SUPABASE, "supabase_secret_key": SecretStr("eyJhbGciOi")}, "SUPABASE_SECRET_KEY"),
        ({**SUPABASE, "supabase_url": "http://project.example"}, "SUPABASE_URL"),
        ({**SUPABASE, "supabase_url": "https://user:pw@project.example"}, "SUPABASE_URL"),
        ({**SUPABASE, "supabase_url": f"{URL}/rest/v1"}, "SUPABASE_URL"),
        ({**SUPABASE, "supabase_storage_bucket": "a/../b"}, "SUPABASE_STORAGE_BUCKET"),
    ],
)
def test_a_wrong_storage_setting_stops_the_start(values: dict[str, Any], name: str) -> None:
    with pytest.raises(ConfigurationError, match=name) as caught:
        open_storage(settings(**values))
    assert "eyJ" not in str(caught.value)


# ---------------------------------------------------------------- listing, for the daily clean-up
SUBMISSION = "0f8fad5b-d9cb-469f-a165-70867728950e"
FILE = "7c9e6679-7425-40de-944b-e07fc1f90ae7"
OTHER = "16fd2706-8baf-433b-82eb-8c7fada847da"


async def test_every_stored_file_is_listed_with_its_age(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    await storage.save(PATH, b"x")
    await storage.save(f"submissions/{SUBMISSION}/{OTHER}", b"y")
    (tmp_path / "submissions" / "notes.txt").write_text("not ours")
    (tmp_path / "submissions" / SUBMISSION / "notes.txt").write_text("not ours either")
    (tmp_path / "elsewhere.txt").write_text("not ours either")
    (tmp_path / "submissions" / SUBMISSION / FILE.replace("7c9e", "aaaa")).mkdir()
    found = await storage.stored_files()
    assert sorted(one.path for one in found) == sorted([PATH, f"submissions/{SUBMISSION}/{OTHER}"])
    assert all(one.created_at is not None and one.created_at.tzinfo is not None for one in found)


async def test_an_empty_folder_has_no_files(tmp_path: Path) -> None:
    assert await LocalStorage(tmp_path).stored_files() == []


async def test_a_missing_folder_cannot_be_listed(tmp_path: Path) -> None:
    with pytest.raises(StorageError):
        await LocalStorage(tmp_path / "gone").stored_files()


class Listing:
    """Answers lists like the storage service: one level at a time, in pages."""

    def __init__(self, folders: dict[str, list[dict[str, Any]]], status: int = 200) -> None:
        self.folders = folders
        self.status = status
        self.asked: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.asked.append(body | {"url": str(request.url), "method": request.method})
        entries = self.folders.get(body["prefix"], [])
        page = entries[body["offset"] : body["offset"] + body["limit"]]
        return httpx.Response(self.status, json=page if self.status == 200 else {"code": "x"})


def listed(fake: Listing) -> SupabaseStorage:
    return supabase_storage(URL, SecretStr(KEY), "submissions", transport=httpx.MockTransport(fake))


async def test_supabase_lists_the_files_of_every_submission() -> None:
    fake = Listing(
        {
            "submissions": [{"name": SUBMISSION, "id": None}, {"name": "strange", "id": None}],
            f"submissions/{SUBMISSION}": [
                {"name": FILE, "id": "1", "created_at": "2026-01-02T03:04:05.000Z"},
                {"name": OTHER, "id": "2"},  # without a time
                {"name": "notes.txt", "id": "3", "created_at": "2026-01-02T03:04:05Z"},
            ],
        }
    )
    found = {one.path: one.created_at for one in await listed(fake).stored_files()}
    assert set(found) == {PATH, f"submissions/{SUBMISSION}/{OTHER}"}
    assert found[PATH] == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert found[f"submissions/{SUBMISSION}/{OTHER}"] is None
    first = fake.asked[0]
    assert (first["method"], first["url"]) == ("POST", f"{URL}/storage/v1/object/list/submissions")
    assert [one["prefix"] for one in fake.asked] == ["submissions", f"submissions/{SUBMISSION}"]


async def test_supabase_is_asked_page_by_page() -> None:
    many = [{"name": f"not-a-submission-{index}", "id": None} for index in range(2500)]
    fake = Listing({"submissions": many})
    assert await listed(fake).stored_files() == []
    pages = [one["offset"] for one in fake.asked if one["prefix"] == "submissions"]
    assert pages == [0, 1000, 2000]


@pytest.mark.parametrize("created_at", ["yesterday", 5, "2026-01-02T03:04:05"])
async def test_a_time_that_cannot_be_read_is_unknown(created_at: object) -> None:
    fake = Listing(
        {
            "submissions": [{"name": SUBMISSION, "id": None}],
            f"submissions/{SUBMISSION}": [{"name": FILE, "id": "1", "created_at": created_at}],
        }
    )
    [found] = await listed(fake).stored_files()
    assert found.created_at is None


@pytest.mark.parametrize("answer", [{"not": "a list"}, ["not an entry"], [{"id": None}]])
async def test_a_strange_listing_is_a_problem(answer: object) -> None:
    storage, _ = supabase(httpx.Response(200, json=answer))
    with pytest.raises(StorageError):
        await storage.stored_files()


async def test_a_listing_that_is_no_json_is_a_problem() -> None:
    storage, _ = supabase(httpx.Response(200, content=b"no json"))
    with pytest.raises(StorageError):
        await storage.stored_files()


async def test_a_listing_that_fails_is_a_problem() -> None:
    with pytest.raises(StorageError):
        await listed(Listing({}, status=400)).stored_files()
