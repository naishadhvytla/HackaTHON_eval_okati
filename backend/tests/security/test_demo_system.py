"""The demo system has a known password and evaluators that follow a script. It stays on one
computer, and the real programs never use anything of it."""

import ast
from pathlib import Path

import pytest

from e2e.stack import only_this_computer

BACKEND = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("page", ["http://localhost:3000", "http://127.0.0.1:3100"])
def test_the_demo_runs_for_a_page_on_this_computer(page: str) -> None:
    assert only_this_computer(page) == page


@pytest.mark.parametrize(
    "page",
    ["https://dual-lens.example", "http://192.168.1.4:3000", "http://localhost.example", "", "x"],
)
def test_the_demo_refuses_a_page_that_is_somewhere_else(page: str) -> None:
    with pytest.raises(SystemExit, match="this computer"):
        only_this_computer(page)


def test_the_real_programs_use_nothing_of_the_demo() -> None:
    files = [
        path for folder in ("app", "worker", "scripts") for path in (BACKEND / folder).rglob("*.py")
    ]
    assert len(files) > 50
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not [name for name in names if name.split(".")[0] == "e2e"], path
