"""Reading a file in a separate process that can always be stopped (SEC-12, TC-05).

A crafted file can make a parser run for hours or use all the memory. The parser therefore runs in
its own process, with a time limit, with a memory limit where the system supports one, and without
the environment variables that hold this program's keys. If the process sends nonsense, the file is
unreadable and a judge decides. If it is too slow or crashes, the file may be bad or this computer
may be too busy: the caller tries again before it counts (DEC-89).

The answer comes back as plain JSON, never as a pickled object: unpickling would let a parser that
was taken over run code here.
"""

import json
import multiprocessing
import os
import sys
import threading
from dataclasses import asdict
from multiprocessing.connection import Connection, wait
from typing import Final

from pydantic import TypeAdapter, ValidationError

from app.intake.extract import Extraction, Unreadable, UnreadableFileError, extract
from app.intake.validate import FileKind

DEFAULT_TIMEOUT_SECONDS: Final = 60.0
MAX_MEMORY_BYTES: Final = 1024 * 1024 * 1024
MAX_ANSWER_BYTES: Final = 16 * 1024 * 1024
_EXTRACTION: Final = TypeAdapter(Extraction)


def limit_memory() -> None:
    """Linux only. On Windows the time limit and the size checks have to be enough."""
    if sys.platform != "win32":
        import resource  # noqa: PLC0415 - does not exist on Windows

        resource.setrlimit(resource.RLIMIT_AS, (MAX_MEMORY_BYTES, MAX_MEMORY_BYTES))


def lock_down() -> None:
    """Runs first in the child, before it looks at the file."""
    os.environ.clear()
    limit_memory()


def answer(kind: str, data: bytes) -> bytes:
    try:
        extraction = extract(FileKind(kind), data)
    except UnreadableFileError as exc:
        return json.dumps({"unreadable": exc.code.value}).encode()
    except Exception:  # noqa: BLE001 - the parent must always get an answer
        return json.dumps({"unreadable": Unreadable.CORRUPT.value}).encode()
    return json.dumps(asdict(extraction)).encode()


def run_child(kind: str, data: bytes, sender: Connection) -> None:
    lock_down()
    sender.send_bytes(answer(kind, data))


def _understand(raw: bytes) -> Extraction:
    message = json.loads(raw)
    if "unreadable" in message:
        raise UnreadableFileError(Unreadable(message["unreadable"]))
    return _EXTRACTION.validate_python(message)


def extract_safely(
    kind: FileKind, data: bytes, *, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
) -> Extraction:
    """Like ``extract``, in a process of its own. It blocks, so call it from a thread."""
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=run_child, args=(kind.value, data, sender), daemon=True)
    too_slow = threading.Event()

    def stop() -> None:
        too_slow.set()
        process.kill()

    # Killing the child ends the read below, even if the child stalls halfway through its answer.
    deadline = threading.Timer(timeout_seconds, stop)
    process.start()
    sender.close()  # so that a child that dies is noticed at once
    deadline.start()
    try:
        # Also wait for the process itself. If it ends while it is starting, Windows keeps the pipe
        # open, and reading from it would wait forever.
        wait([receiver, process.sentinel])
        if not receiver.poll():
            raise EOFError
        return _understand(receiver.recv_bytes(MAX_ANSWER_BYTES))
    except (EOFError, OSError):
        code = Unreadable.TIMED_OUT if too_slow.is_set() else Unreadable.READER_FAILED
        raise UnreadableFileError(code) from None
    except (ValueError, TypeError, RecursionError, ValidationError):
        raise UnreadableFileError(Unreadable.CORRUPT) from None
    finally:
        deadline.cancel()
        process.kill()
        process.join()
        receiver.close()
