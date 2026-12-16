"""Building a package without stopping the other jobs of the worker (NFR-02)."""

import os

import pytest

from app.guard.redaction import Identity
from app.intake.extract import Block
from app.intake.gather import NotReadyError
from app.package.builder import (
    BuiltPackage,
    PackageInputs,
    ProjectForm,
    ReadFile,
    Repository,
    build_package,
)
from tests.support.builders import sample_rubric
from worker import building
from worker.building import build_apart


def inputs(chars: int) -> PackageInputs:
    text = ("Asha shortened the queue. " * (chars // 26 + 1))[:chars]
    return PackageInputs(
        problem_statement="p",
        rubric=sample_rubric(),
        prompt_version="v",
        form=ProjectForm("t", "a", "l", "x"),
        files=(ReadFile((Block("p1", "page 1", "text", text),)),),
        repository=Repository(readme="# Queue"),
        identity=Identity(people=("Asha Rao",)),
        max_chars=1000,
    )


@pytest.mark.parametrize("chars", [100, building.LARGE_CHARS + 1])
async def test_the_package_is_the_same_wherever_it_is_built(chars: int) -> None:
    assert await build_apart(inputs(chars)) == build_package(inputs(chars))


@pytest.mark.parametrize(
    ("chars", "same_process"), [(100, True), (building.LARGE_CHARS + 1, False)]
)
async def test_only_a_large_package_gets_its_own_process(
    monkeypatch: pytest.MonkeyPatch, chars: int, same_process: bool
) -> None:
    monkeypatch.setattr(building, "build_package", _process_id)
    built = await build_apart(inputs(chars))
    assert (built.hidden_characters == os.getpid()) is same_process


async def test_a_computer_that_is_too_slow_is_not_held_against_the_team(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(building, "BUILD_SECONDS", 0.01)
    with pytest.raises(NotReadyError, match="BUILDING_FAILED"):
        await build_apart(inputs(building.LARGE_CHARS + 1))


async def test_a_process_that_is_stopped_is_not_held_against_the_team(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(building, "build_package", _stop)
    with pytest.raises(NotReadyError, match="BUILDING_FAILED"):
        await build_apart(inputs(building.LARGE_CHARS + 1))


def _stop(_: PackageInputs) -> BuiltPackage:
    os._exit(1)


def _process_id(_: PackageInputs) -> BuiltPackage:
    return BuiltPackage(None, (), os.getpid(), {})
