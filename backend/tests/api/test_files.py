"""Opening an uploaded file through a signed link, on a development computer (SEC-04, FR-05(b))."""

import asyncio
from pathlib import Path

import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from app.api.main import create_app
from app.api.services import Services
from app.intake.storage import LocalStorage, SupabaseStorage, supabase_storage
from tests.support.api import application, client, settings, unreachable_engine

PATH = "submissions/0f8fad5b-d9cb-469f-a165-70867728950e/7c9e6679-7425-40de-944b-e07fc1f90ae7"


@pytest.fixture
async def storage(tmp_path: Path) -> LocalStorage:
    storage = LocalStorage(tmp_path)
    await storage.save(PATH, b"<script>alert(1)</script>")
    return storage


def _app(storage: LocalStorage | SupabaseStorage) -> FastAPI:
    return create_app(settings(), Services(engine=unreachable_engine(), storage=storage))


async def test_a_signed_link_downloads_the_file_and_never_shows_it(storage: LocalStorage) -> None:
    link = await storage.signed_url(PATH, name='Rapport "été".pdf', seconds=60)
    async with client(_app(storage)) as session:
        response = await session.get(link)
    assert response.content == b"<script>alert(1)</script>"
    assert response.headers["content-type"] == "application/octet-stream"
    disposition = response.headers["content-disposition"]
    assert disposition == "attachment; filename*=UTF-8''Rapport%20%22%C3%A9t%C3%A9%22.pdf"


async def test_signed_url_expiry(storage: LocalStorage) -> None:
    link = await storage.signed_url(PATH, name="a.pdf", seconds=1)
    await asyncio.sleep(1.1)
    async with client(_app(storage)) as session:
        response = await session.get(link)
    assert response.status_code == 404


async def test_without_a_valid_link_nothing_is_found(storage: LocalStorage) -> None:
    async with client(_app(storage)) as session:
        for path in (f"/files/{PATH}", "/files/forged.token", "/files/"):
            response = await session.get(path)
            assert (response.status_code, response.json()["error"]["code"]) == (404, "NOT_FOUND")


async def test_a_link_to_a_deleted_file_finds_nothing(storage: LocalStorage) -> None:
    link = await storage.signed_url(PATH, name="a.pdf", seconds=60)
    await storage.delete([PATH])
    async with client(_app(storage)) as session:
        assert (await session.get(link)).status_code == 404


async def test_with_supabase_the_api_serves_no_files() -> None:

    remote = supabase_storage("https://project.example", SecretStr("sb_secret_x"), "submissions")
    async with client(_app(remote)) as session:
        assert (await session.get("/files/x")).status_code == 404
    assert not [r for r in _app(remote).routes if getattr(r, "path", "").startswith("/files")]
    await remote.aclose()


async def test_the_api_says_that_it_is_alive_without_the_database() -> None:
    async with client(application()) as session:
        alive = await session.get("/health")
        ready = await session.get("/ready")
    assert (alive.status_code, alive.json()) == (200, {"status": "ok"})
    assert (ready.status_code, ready.json()["error"]["code"]) == (503, "UNAVAILABLE")
