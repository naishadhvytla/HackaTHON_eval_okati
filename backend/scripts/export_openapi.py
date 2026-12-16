"""Write the description of the API for the frontend:

    cd backend; uv run python -m scripts.export_openapi
    cd frontend; npm run api:types

The frontend's types are generated from it. A test fails if the stored description is out of date.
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

TARGET: Final = Path(__file__).resolve().parents[2] / "frontend" / "openapi.json"


def describe() -> str:
    settings = Settings.model_construct(app_env="development", cors_allowed_origins=())
    engine = create_async_engine("postgresql+asyncpg://nobody@127.0.0.1:1/none")
    app = create_app(settings, Services(engine=engine, storage=LocalStorage(Path("nowhere"))))
    return json.dumps(app.openapi(), indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    TARGET.write_text(describe(), encoding="utf-8", newline="\n")
    print(f"Written: {TARGET}")


if __name__ == "__main__":
    main()
