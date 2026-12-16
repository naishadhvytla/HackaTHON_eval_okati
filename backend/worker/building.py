"""Building a package without stopping the worker's other jobs (NFR-02).

Building is pure computation. For the largest submission allowed it takes more than a minute, and
Python lets nothing else in this process run during most of it: evaluator calls of other teams
would time out. Large evidence is therefore built in a process of its own.
"""

import asyncio
import multiprocessing
from concurrent.futures import BrokenExecutor, ProcessPoolExecutor
from typing import Final

from app.intake.gather import NotReadyError
from app.package.builder import BuiltPackage, PackageInputs, build_package

LARGE_CHARS: Final = 200_000
# The largest submission allowed, 5.5 million characters, took 100 s on a busy laptop.
BUILD_SECONDS: Final = 180.0


def _size(inputs: PackageInputs) -> int:
    readme = inputs.repository.readme if inputs.repository is not None else ""
    return len(readme) + sum(len(block.text) for file in inputs.files for block in file.blocks)


async def build_apart(inputs: PackageInputs) -> BuiltPackage:
    """Like ``build_package``. NotReadyError if this computer was too slow or stopped it."""
    if _size(inputs) <= LARGE_CHARS:
        return await asyncio.to_thread(build_package, inputs)
    pool = ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"))
    try:
        async with asyncio.timeout(BUILD_SECONDS):
            return await asyncio.get_running_loop().run_in_executor(pool, build_package, inputs)
    except (TimeoutError, BrokenExecutor):
        msg = "BUILDING_FAILED"
        raise NotReadyError(msg) from None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
