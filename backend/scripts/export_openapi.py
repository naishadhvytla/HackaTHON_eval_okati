"""Write the description of the API for the frontend, and its reference for people:

    cd backend; uv run python -m scripts.export_openapi
    cd frontend; npm run api:types

The frontend's types are generated from it, and ``docs/API.md`` lists every operation. A test fails
if either is out of date.
It needs no database and no settings: nothing is called.
"""

import json
from pathlib import Path
from typing import Final

from sqlalchemy.ext.asyncio import create_async_engine

from app.api.main import create_app
from app.api.services import Services
from app.config import Settings
from app.intake.storage import LocalStorage

ROOT: Final = Path(__file__).resolve().parents[2]
TARGET: Final = ROOT / "frontend" / "openapi.json"
REFERENCE: Final = ROOT / "docs" / "API.md"
_ORDER: Final = ("get", "post", "put", "patch", "delete")


def describe() -> str:
    settings = Settings.model_construct(app_env="development", cors_allowed_origins=())
    engine = create_async_engine("postgresql+asyncpg://nobody@127.0.0.1:1/none")
    app = create_app(settings, Services(engine=engine, storage=LocalStorage(Path("nowhere"))))
    return json.dumps(app.openapi(), indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def _line(text: str | None) -> str:
    return " ".join((text or "").split()).replace("|", "\\|")


def reference() -> str:
    """Every operation, grouped by its tag, with what it does."""
    described = json.loads(describe())
    groups: dict[str, list[str]] = {}
    for path, operations in sorted(described["paths"].items()):
        for method in sorted(operations, key=_ORDER.index):
            operation = operations[method]
            tag = (operation.get("tags") or ["other"])[0]
            signed_in = "yes" if operation.get("security") else "no"
            title, more = _line(operation.get("summary")), _line(operation.get("description"))
            what = f"**{title}**. {more}" if more and more != title else f"**{title}**"
            groups.setdefault(tag, []).append(
                f"| `{method.upper()}` | `{path}` | {signed_in} | {what} |"
            )
    parts = [
        "# API reference",
        "",
        "Generated from the API by `cd backend; uv run python -m scripts.export_openapi`; do not",
        "edit it by hand. The full description, with every field, is",
        "[`frontend/openapi.json`](../frontend/openapi.json). While the API runs in development,",
        "`/docs` shows the same interactively.",
        "",
        "A signed-in call carries `Authorization: Bearer <token from Supabase sign-in>`. Errors",
        'always have the same shape: `{"error": {"code", "message", "fields", "request_id"}}`.',
    ]
    for tag in sorted(groups):
        parts += ["", f"## {tag.capitalize()}", "", "| Method | Path | Signed in | What it does |"]
        parts += ["|---|---|---|---|", *groups[tag]]
    return "\n".join(parts) + "\n"


def main() -> None:
    TARGET.write_text(describe(), encoding="utf-8", newline="\n")
    REFERENCE.write_text(reference(), encoding="utf-8", newline="\n")
    print(f"Written: {TARGET} and {REFERENCE}")


if __name__ == "__main__":
    main()
