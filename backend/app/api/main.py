"""Putting the API together (SRS 6.3, SEC-06, SEC-08).

There is no page that documents the API: it would need scripts from another site. In development,
``/openapi.json`` describes it, and the frontend's types are generated from that.
"""

from typing import Any, Final

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from app.api import (
    accounts,
    admin,
    evaluations,
    hackathons,
    health,
    reports,
    results,
    reviews,
    rubrics,
    submissions,
    teams,
)
from app.api.errors import ErrorResponse, handle_errors, refuse_too_large
from app.api.local_files import local_files
from app.api.services import Services
from app.api.shield import Shield
from app.config import Settings
from app.intake.storage import LocalStorage

MAX_REQUEST_BYTES: Final = 1024 * 1024  # an upload route sets its own ``max_body_size``
_ERRORS: Final[dict[int | str, dict[str, Any]]] = {
    "4XX": {"model": ErrorResponse, "description": "The request was refused"},
    "5XX": {"model": ErrorResponse, "description": "The service has a problem"},
}


def _operation_name(route: APIRoute) -> str:
    """Such as ``teams_list_items``. It becomes the name in the frontend's types."""
    return "_".join([*map(str, route.tags[:1]), route.name])


def create_app(settings: Settings, services: Services) -> FastAPI:
    is_production = settings.app_env == "production"
    app = FastAPI(
        title="Dual Lens",
        docs_url=None,
        redoc_url=None,
        openapi_url=None if is_production else "/openapi.json",
        redirect_slashes=False,
        responses=_ERRORS,
        dependencies=[Depends(refuse_too_large)],
        generate_unique_id_function=_operation_name,
    )
    app.state.services = services
    handle_errors(app)
    app.include_router(health.router)
    app.include_router(accounts.router)
    app.include_router(accounts.admin_router)
    parts = (hackathons, rubrics, teams, submissions, evaluations, reviews, results, reports, admin)
    for part in parts:
        app.include_router(part.router)
    if isinstance(services.storage, LocalStorage):
        app.include_router(local_files(services.storage))
    # The last one added is the outermost. The size limit needs the shield around it, and our web
    # page must be able to read every error.
    app.add_middleware(RequestBodyLimitMiddleware, max_body_size=MAX_REQUEST_BYTES)
    app.add_middleware(Shield, https_only=is_production)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    return app
