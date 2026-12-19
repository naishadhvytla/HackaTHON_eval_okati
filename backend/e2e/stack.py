"""Start the whole system on this computer, without Supabase and without an AI:

    docker compose up -d db
    cd backend; uv run python -m e2e.stack
    cd frontend; npm run demo

Then open http://localhost:3000 and sign in with one of the accounts it prints. With ``DEMO_FILL=1``
the nine projects of ``demo/`` are already handed in and evaluated. Everything starts
empty each time: the database ``dual_lens_demo`` is deleted and made again. Nothing here may ever be
used for real projects: the evaluators follow a script (see ``e2e.evaluators``).
"""

import asyncio
import json
import os
import secrets
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit

import httpx
import uvicorn
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from alembic import command
from app.api.main import create_app
from app.api.services import Services, defaults_from
from app.auth.tokens import TokenVerifier
from app.config import ModelPrice, Settings
from app.db.models import APP_ROLE
from app.domain.roles import Role
from app.evaluation.orchestrator import EvaluationPolicy
from app.evaluation.prompts import PROMPT_VERSION
from app.evaluation.retry import RetryPolicy
from app.intake.github import github_client
from app.intake.storage import LocalStorage
from app.reports.benchmark import measure
from app.startup import configure_logging
from e2e.auth import AuthServer, create_auth_app
from e2e.evaluators import ScriptedAdvisor, ScriptedEvaluator
from e2e.fill import fill
from e2e.recorded import RecordedEvaluator, recorded_evaluators
from worker.runner import WorkerConfig, run_worker

BACKEND: Final = Path(__file__).resolve().parents[1]
DATABASE: Final = "dual_lens_demo"
LOGIN: Final = "dual_lens_demo_login"
API_PORT: Final = int(os.environ.get("DEMO_API_PORT", "8000"))
AUTH_PORT: Final = int(os.environ.get("DEMO_AUTH_PORT", "54321"))
PAGE: Final = os.environ.get("DEMO_PAGE", "http://localhost:3000")
FILL: Final = os.environ.get("DEMO_FILL") == "1"
FREE: Final = ModelPrice(input=Decimal(0), output=Decimal(0))
MODELS: Final = ("scripted-a", "scripted-b")
# For this program only. They exist nowhere else, and only while it runs.
PASSWORD: Final = "demo-password"  # noqa: S105
PEOPLE: Final[tuple[tuple[str, str, tuple[Role, ...]], ...]] = (
    ("admin@demo.test", "Ada Admin", (Role.ADMINISTRATOR,)),
    ("organizer@demo.test", "Olga Organizer", (Role.ORGANIZER,)),
    ("judge@demo.test", "Jo Judge", (Role.JUDGE,)),
    ("asha@demo.test", "Asha Rao", ()),
    ("ben@demo.test", "Ben Li", ()),
)


def only_this_computer(page: str) -> str:
    """Everybody may know the password, so nobody else may reach the demo."""
    if urlsplit(page).hostname not in {"localhost", "127.0.0.1"}:
        msg = f"The demo system is for pages on this computer only, not for {page!r}."
        raise SystemExit(msg)
    return page


def _url(database: str) -> URL:
    values = dotenv_values(BACKEND.parent / ".env") | dict(os.environ)
    return URL.create(
        "postgresql+asyncpg",
        username=values.get("POSTGRES_USER") or "dual_lens",
        password=values.get("POSTGRES_PASSWORD"),
        host="127.0.0.1",
        port=int(values.get("POSTGRES_PORT") or 5432),
        database=database,
    )


async def _recreate() -> None:
    admin = create_async_engine(_url("postgres"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)"))
        await connection.execute(text(f"CREATE DATABASE {DATABASE}"))
    await admin.dispose()


def _migrate() -> None:
    os.environ["DATABASE_URL"] = _url(DATABASE).render_as_string(hide_password=False)
    command.upgrade(Config(str(BACKEND / "alembic.ini")), "head")


async def _fill(server: AuthServer) -> AsyncEngine:
    """The accounts, and the same limited login that production uses."""
    password = secrets.token_hex(16)
    owner = create_async_engine(_url(DATABASE))
    async with owner.begin() as connection:
        await connection.execute(text(f"DROP ROLE IF EXISTS {LOGIN}"))
        await connection.execute(
            text(f"CREATE ROLE {LOGIN} LOGIN PASSWORD '{password}' IN ROLE {APP_ROLE}")
        )
        for email, name, roles in PEOPLE:
            person = {"id": server.add(email, PASSWORD).id, "email": email, "name": name}
            await connection.execute(
                text("INSERT INTO users (id, email) VALUES (:id, :email)"), person
            )
            await connection.execute(
                text(
                    "INSERT INTO user_profiles (user_id, display_name, college) "
                    "VALUES (:id, :name, 'Hilltop College')"
                ),
                person,
            )
            for role in (Role.STUDENT, *roles):
                await connection.execute(
                    text("INSERT INTO user_roles (user_id, role) VALUES (:id, :role)"),
                    person | {"role": role.value},
                )
        # Scripts have no quality to measure. An exception says so, as it would for real models.
        await connection.execute(
            text(
                "WITH run AS (INSERT INTO benchmark_runs "
                "(model_a, model_b, prompt_version, gold_set, metrics, meets_all) "
                "VALUES (:a, :b, :prompt, repeat('0', 64), CAST(:metrics AS jsonb), false) "
                "RETURNING id) "
                "INSERT INTO benchmark_approvals (run_id, approved_by, justification) "
                "SELECT run.id, users.id, 'The evaluators of the demo follow a script.' "
                "FROM run, users WHERE users.email = :admin"
            ),
            {
                "a": MODELS[0],
                "b": MODELS[1],
                "prompt": PROMPT_VERSION,
                "metrics": json.dumps(measure([], [], is_live=False).to_json()),
                "admin": PEOPLE[0][0],
            },
        )
    await owner.dispose()
    return create_async_engine(_url(DATABASE).set(username=LOGIN, password=password))


def _evaluators() -> tuple[RecordedEvaluator, RecordedEvaluator]:
    """The projects of the demo pack get their recorded answers, all others follow the script."""
    first, second = recorded_evaluators()
    return (
        RecordedEvaluator(MODELS[0], first.answers, ScriptedEvaluator(MODELS[0], is_second=False)),
        RecordedEvaluator(MODELS[1], second.answers, ScriptedEvaluator(MODELS[1], is_second=True)),
    )


async def _fill_with_demo(server: AuthServer, api: uvicorn.Server) -> None:
    while not api.started:  # noqa: ASYNC110 - uvicorn has no event for it
        await asyncio.sleep(0.1)

    def token(email: str) -> str:
        user = server.users.get(email) or server.add(email, PASSWORD)
        return str(server.session(user)["access_token"])

    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{API_PORT}", timeout=60) as http:
        await fill(http, token)
    print("The demo pack is in. Jo Judge has projects to judge.", flush=True)


async def _serve(folder: Path) -> None:
    server = AuthServer(f"http://127.0.0.1:{AUTH_PORT}")
    engine = await _fill(server)
    settings = Settings.model_construct(
        app_env="development",
        cors_allowed_origins=(PAGE,),
        auto_finalization_enabled=True,
        advisor_enabled=True,
        evaluator_a_model=MODELS[0],
        evaluator_b_model=MODELS[1],
    )
    storage = LocalStorage(folder)
    services = Services(
        engine=engine,
        storage=storage,
        tokens=TokenVerifier(server.issuer, httpx.AsyncClient()),
        defaults=defaults_from(settings),
        models=MODELS,
        has_advisor=True,
    )
    worker = WorkerConfig(
        evaluators=_evaluators(),
        providers=("scripted", "scripted"),
        storage=storage,
        github=github_client(None),
        policy=EvaluationPolicy(
            retry=RetryPolicy(backoff_base_seconds=0.1, backoff_jitter_seconds=0)
        ),
        auto_finalization_enabled=True,
        advisor=ScriptedAdvisor(),
        advisor_enabled=True,
        prices=dict.fromkeys((*MODELS, ScriptedAdvisor().model), FREE),
        poll_seconds=0.5,
    )
    stop = asyncio.Event()
    servers = [
        uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        for app, port in (
            (create_app(settings, services), API_PORT),
            (create_auth_app(server, PAGE), AUTH_PORT),
        )
    ]
    print(f"Ready. Open {PAGE}. The password of every account is: {PASSWORD}", flush=True)
    for email, name, roles in PEOPLE:
        print(f"  {email:22} {name} {', '.join(role.value.lower() for role in roles)}", flush=True)

    async def serve() -> None:
        await asyncio.gather(*(one.serve() for one in servers))
        stop.set()

    async with asyncio.TaskGroup() as group:
        group.create_task(run_worker(engine, worker, stop))
        group.create_task(serve())
        if FILL:
            group.create_task(_fill_with_demo(server, servers[0]))
    await engine.dispose()


def main() -> None:
    only_this_computer(PAGE)
    configure_logging()
    asyncio.run(_recreate())
    _migrate()
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(_serve(Path(folder)))


if __name__ == "__main__":
    main()
