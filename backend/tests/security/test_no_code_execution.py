"""Student code never runs (SEC-12, invariant 12).

Files are only read as data. This looks at the source of everything that touches them: none of it
may start a program, load code by name, or turn text into code. Two modules start a process of
their own for safety. There, the test checks that the process runs only a function of ours.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
TOUCH_FILES = sorted(
    path
    for folder in ("app/intake", "app/guard", "app/package", "worker")
    for path in (BACKEND / folder).rglob("*.py")
)
FORBIDDEN_MODULES = {
    *("subprocess", "pty", "runpy", "importlib", "imp", "code", "codeop", "ctypes", "pickle"),
    *("marshal", "shelve", "dill", "cloudpickle", "docker", "paramiko"),
}
FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "execfile"}
FORBIDDEN_OS = {"system", "popen", "startfile", "fork", "forkpty", "posix_spawn"}
OWN_PROCESSES = {"app/intake/sandbox.py", "worker/building.py"}


def _name(path: Path) -> str:
    return path.relative_to(BACKEND).as_posix()


def _problems(source: str) -> Iterator[str]:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules = {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            modules = {(node.module or "").split(".")[0]}
        else:
            modules = set()
        yield from (f"imports {module}" for module in modules & FORBIDDEN_MODULES)
        called = node.func if isinstance(node, ast.Call) else None
        if isinstance(called, ast.Name) and called.id in FORBIDDEN_CALLS:
            yield f"calls {called.id}"
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            starts_program = node.attr in FORBIDDEN_OS or node.attr.startswith(("exec", "spawn"))
            if node.value.id == "os" and starts_program:
                yield f"uses os.{node.attr}"


@pytest.mark.parametrize("path", TOUCH_FILES, ids=_name)
def test_nothing_that_reads_student_files_can_run_them(path: Path) -> None:
    assert list(_problems(path.read_text(encoding="utf-8"))) == []


def test_only_two_modules_start_a_process() -> None:
    users = {
        _name(path) for path in TOUCH_FILES if "multiprocessing" in path.read_text(encoding="utf-8")
    }
    assert users == OWN_PROCESSES


def _started(tree: ast.AST) -> Iterator[ast.expr]:
    """What a new process runs: ``target=...``, or the second argument of ``run_in_executor``."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield from (keyword.value for keyword in node.keywords if keyword.arg == "target")
            if isinstance(node.func, ast.Attribute) and node.func.attr == "run_in_executor":
                yield node.args[1]


@pytest.mark.parametrize("name", sorted(OWN_PROCESSES))
def test_our_own_processes_run_a_function_of_ours(name: str) -> None:
    tree = ast.parse((BACKEND / name).read_text(encoding="utf-8"))
    ours = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)} | {
        alias.name
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app.")
        for alias in node.names
    }
    started = [value.id if isinstance(value, ast.Name) else "?" for value in _started(tree)]
    assert started
    assert set(started) <= ours


@pytest.mark.parametrize(
    "source",
    [
        "import subprocess",
        "from importlib import import_module",
        "eval('1')",
        "import os\nos.system('dir')",
        "import os\nos.execv('a', [])",
    ],
)
def test_the_check_itself_finds_what_it_looks_for(source: str) -> None:
    assert list(_problems(source)) != []
