"""Downloads from ``LocalStorage`` through a signed link (SEC-04). Supabase serves its own."""

import time
from urllib.parse import quote

from fastapi import APIRouter, Response

from app.api.errors import ApiError, ErrorCode
from app.intake.storage import LocalStorage


def local_files(storage: LocalStorage) -> APIRouter:
    router = APIRouter()

    @router.get("/files/{token}", include_in_schema=False)
    async def download(token: str) -> Response:
        """Always a download: a browser must never show a file that a student uploaded."""
        opened = storage.links.open(token, time.time())
        data = None if opened is None else await storage.read(opened[0])
        if opened is None or data is None:
            raise ApiError(ErrorCode.NOT_FOUND)
        name = quote(opened[1], safe="")
        return Response(
            data,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"},
        )

    return router
