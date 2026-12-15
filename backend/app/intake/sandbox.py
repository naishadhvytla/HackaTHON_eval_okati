"""Reading a file in a separate process that can always be stopped (SEC-12, TC-05).

A crafted file can make a parser run for hours or use all the memory. The parser therefore runs in
its own process, with a time limit, and with a memory limit where the system supports one. If the
process is too slow, crashes or sends nonsense, the file is unreadable and a judge decides.

The answer comes back as plain JSON, never as a pickled object: unpickling would let a parser that
was taken over run code here.
"""

import json
import multiprocessing
import sys
from dataclasses import asdict
from multiprocessing.connection import Connection
from typing import Final

from pydantic import TypeAdapter, ValidationError

from app.intake.extract import Block, Unreadable, UnreadableFileError, extract
from app.intake.validate import FileKind

DEFAULT_TIMEOUT_SECONDS: Final = 60.0
MAX_MEMORY_BYTES: Final = 1024 * 1024 * 1024
MAX_ANSWER_BYTES: Final = 16 * 1024 * 1024
_BLOCKS: Final = TypeAdapter(tuple[Block, ...])


def limit_memory() -> None:
    """Linux only. On Windows the time limit and the size checks have to be enough."""
    if sys.platform != "win32":
        import resource  # noqa: PLC0415 - does not exist on Windows

        resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY_BYTES, MAX_MEMORY_BYTES))


def answer(kind: str, data: bytes) -> bytes:
    try:
        blocks = extract(FileKind(kind), data)
    except UnreadableFileError as exc:
        return json.dumps({"unreadable": exc.code.value}).encode()
    except Exception:  # noqa: BLE001 - the parent must always get an answer
        return json.dumps({"unreadable": Unreadable.CORRUPT.value}).encode()
    return json.dumps({"blocks": [asdict(block) for block in blocks]}).encode()


def run_child(kind: str, data: bytes, sender: Connection) -> None:
    limit_memory()
    sender.send_bytes(answer(kind, data))


def _understand(raw: bytes) -> tuple[Block, ...]:
    message = json.loads(raw)
    if "unreadable" in message:
        raise UnreadableFileError(Unreadable(message["unreadable"]))
    return _BLOCKS.validate_python(message["blocks"])


def extract_safely(
    kind: FileKind, data: bytes, *, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
) -> tuple[Block, ...]:
    """Like ``extract``, in a process of its own. It blocks, so call it from a thread."""
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=run_child, args=(kind.value, data, sender), daemon=True)
    process.start()
    sender.close()  # so that a child that dies is noticed at once
    try:
        if not receiver.poll(timeout_seconds):
            raise UnreadableFileError(Unreadable.TIMED_OUT)
        return _understand(receiver.recv_bytes(MAX_ANSWER_BYTES))
    except (EOFError, OSError, ValueError, KeyError, TypeError, ValidationError):
        raise UnreadableFileError(Unreadable.CORRUPT) from None
    finally:
        process.kill()
        process.join()
        receiver.close()
