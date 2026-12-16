"""What a browser is told, and which web pages may call the API (SEC-08, SRS 6.3)."""

import pytest
from fastapi import FastAPI

from app.api.errors import ApiError, ErrorCode
from app.config import Settings
from tests.support.api import LIVE, ORIGIN, application, client, settings

PREFLIGHT = {
    "Access-Control-Request-Method": "POST",
    "Access-Control-Request-Headers": "authorization,content-type",
}


@pytest.fixture
def app() -> FastAPI:
    app = application()

    @app.get("/defect")
    async def defect() -> None:
        raise ZeroDivisionError

    @app.get("/busy")
    async def busy() -> None:
        raise ApiError(ErrorCode.TOO_MANY_REQUESTS, headers={"Retry-After": "5"})

    @app.post("/large")
    async def large() -> None:
        raise AssertionError

    return app


ANSWERS = [
    ("GET", "/health", 200),
    ("GET", "/nothing", 404),
    ("GET", "/busy", 429),
    ("GET", "/defect", 500),
    ("GET", "/ready", 503),
    ("POST", "/large", 413),
    ("POST", "/nothing", 413),
]


@pytest.mark.parametrize(("method", "path", "status"), ANSWERS)
async def test_our_web_page_can_read_every_answer_and_each_has_the_security_headers(
    app: FastAPI, method: str, path: str, status: int
) -> None:
    content = b"x" * 1_500_000 if method == "POST" else None
    async with client(app, headers={"Origin": ORIGIN}) as session:
        response = await session.request(method, path, content=content)
    headers = response.headers
    assert response.status_code == status
    assert headers["access-control-allow-origin"] == ORIGIN
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["cache-control"] == "no-store"  # scores must not stay on a shared computer
    assert headers["x-request-id"]
    assert "server" not in headers


@pytest.mark.parametrize(("app_env", "sent"), [("production", True), ("development", False)])
async def test_production_tells_browsers_to_use_https_only(app_env: str, sent: bool) -> None:
    async with client(application(**LIVE, app_env=app_env)) as session:
        headers = (await session.get("/health")).headers
    assert ("strict-transport-security" in headers) is sent


async def test_only_our_own_web_page_may_call_the_api() -> None:
    async with client(application()) as session:
        ours = await session.options("/health", headers=PREFLIGHT | {"Origin": ORIGIN})
        other = await session.options(
            "/health", headers=PREFLIGHT | {"Origin": "https://evil.example"}
        )
    assert ours.headers["access-control-allow-origin"] == ORIGIN
    assert "access-control-allow-credentials" not in ours.headers  # no cookies are used
    assert "access-control-allow-origin" not in other.headers


async def test_our_web_page_can_read_an_error() -> None:
    async with client(application(), headers={"Origin": ORIGIN}) as session:
        response = await session.get("/nothing")
    assert response.headers["access-control-allow-origin"] == ORIGIN
    exposed = response.headers["access-control-expose-headers"].lower()
    assert "x-request-id" in exposed
    assert "retry-after" in exposed


@pytest.mark.parametrize(("app_env", "status"), [("production", 404), ("development", 200)])
async def test_the_description_of_the_api_is_not_public_in_production(
    app_env: str, status: int
) -> None:
    async with client(application(**LIVE, app_env=app_env)) as session:
        assert (await session.get("/openapi.json")).status_code == status
        assert (await session.get("/docs")).status_code == 404  # it would load foreign scripts


def test_origins_are_read_from_one_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", " https://a.example , http://localhost:3000")
    for name in ("EVALUATOR_A_MODEL", "EVALUATOR_A_PROVIDER"):
        monkeypatch.setenv(name, "a")
    for name in ("EVALUATOR_B_MODEL", "EVALUATOR_B_PROVIDER"):
        monkeypatch.setenv(name, "b")
    assert Settings(_env_file=None).cors_allowed_origins == (
        "https://a.example",
        "http://localhost:3000",
    )


def test_there_is_at_least_one_origin() -> None:
    with pytest.raises(ValueError, match="CORS_ALLOWED_ORIGINS"):
        settings(cors_allowed_origins=())


@pytest.mark.parametrize(
    "origin", ["*", "https://a.example/page", "a.example", "ftp://a.example", "https://", ""]
)
def test_an_origin_must_be_exact(origin: str) -> None:
    with pytest.raises(ValueError, match="CORS_ALLOWED_ORIGINS"):
        settings(cors_allowed_origins=(origin,))


def test_production_needs_an_https_origin() -> None:
    with pytest.raises(ValueError, match="CORS_ALLOWED_ORIGINS"):
        settings(**LIVE, app_env="production", cors_allowed_origins=("http://localhost:3000",))
