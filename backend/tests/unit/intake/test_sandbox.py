"""Extraction in a separate process that can always be stopped (SEC-12, TC-05)."""

import json
import os
import sys
import threading
import time
from multiprocessing.connection import Connection
from types import SimpleNamespace

import pytest

from app.intake import sandbox
from app.intake.extract import Block, Extraction, Unreadable, UnreadableFileError
from app.intake.sandbox import extract_safely
from app.intake.validate import FileKind
from tests.support.files import pdf_bytes


def test_the_child_process_returns_the_same_blocks() -> None:
    result = extract_safely(FileKind.PDF, pdf_bytes(["Hello"]))
    assert result == Extraction((Block("p1", "page 1", "text", "Hello"),), pages=1)


def test_the_child_process_reports_why_a_file_is_unreadable() -> None:
    with pytest.raises(UnreadableFileError) as caught:
        extract_safely(FileKind.PDF, pdf_bytes([""]))
    assert caught.value.code is Unreadable.NO_TEXT


def _hang(*_: object) -> None:
    time.sleep(60)


def _die(*_: object) -> None:
    raise SystemExit(1)


def _talk_nonsense(_kind: str, _data: bytes, sender: Connection) -> None:
    sender.send_bytes(b'{"blocks": "nonsense"}')


def _stall_halfway(_kind: str, _data: bytes, sender: Connection) -> None:
    """Announce more bytes than are sent, which keeps a plain read waiting forever."""
    if os.name != "nt":
        os.write(sender.fileno(), bytes([0, 0, 16, 0]) + b"partial")
    time.sleep(60)


def _nest_deeply(_kind: str, _data: bytes, sender: Connection) -> None:
    sender.send_bytes(b"[" * 200_000)


@pytest.mark.parametrize(
    ("child", "code"),
    [
        (_hang, Unreadable.TIMED_OUT),
        (_stall_halfway, Unreadable.TIMED_OUT),
        (_nest_deeply, Unreadable.CORRUPT),
        (_die, Unreadable.READER_FAILED),
        (_talk_nonsense, Unreadable.CORRUPT),
    ],
)
def test_a_child_that_misbehaves_makes_the_file_unreadable(
    monkeypatch: pytest.MonkeyPatch, child: object, code: Unreadable
) -> None:
    monkeypatch.setattr(sandbox, "run_child", child)
    # A busy computer can need seconds to start a process, so only a child that hangs is cut short.
    limit = 5 if code is Unreadable.TIMED_OUT else 60
    started = time.monotonic()
    with pytest.raises(UnreadableFileError) as caught:
        extract_safely(FileKind.PDF, pdf_bytes(["Hello"]), timeout_seconds=limit)
    assert caught.value.code is code
    assert time.monotonic() - started < limit + 15


def test_a_child_stopped_while_it_starts_does_not_block_the_worker() -> None:
    """On Windows the pipe then never reports its end, so waiting for an answer lasted forever."""
    problems: list[Unreadable] = []

    def read() -> None:
        try:
            extract_safely(FileKind.PDF, b"%PDF-", timeout_seconds=0.001)
        except UnreadableFileError as exc:
            problems.append(exc.code)

    reading = threading.Thread(target=read, daemon=True)
    reading.start()
    reading.join(timeout=20)
    assert problems == [Unreadable.TIMED_OUT]


def test_an_unexpected_error_in_the_child_is_reported_as_corrupt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_: object) -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(sandbox, "extract", broken)
    assert sandbox.answer("PDF", b"") == b'{"unreadable": "CORRUPT"}'


def test_the_answer_names_the_reason_a_file_is_unreadable() -> None:
    assert sandbox.answer("PDF", pdf_bytes([""])) == b'{"unreadable": "NO_TEXT"}'


def test_the_child_sends_its_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[bytes] = []

    class Sender:
        def send_bytes(self, data: bytes) -> None:
            sent.append(data)

    monkeypatch.setattr(sandbox, "lock_down", lambda: None)
    sandbox.run_child("MARKDOWN", b"hi", Sender())  # type: ignore[arg-type]
    assert json.loads(sent[0]) == {
        "blocks": [{"anchor": "h1", "location": "section 1", "kind": "text", "text": "hi"}],
        "pages": 0,
        "pages_without_text": 0,
    }


def test_memory_is_limited_where_the_system_supports_it(monkeypatch: pytest.MonkeyPatch) -> None:
    limits: list[object] = []
    resource = SimpleNamespace(RLIMIT_AS=9, setrlimit=lambda *args: limits.append(args))
    monkeypatch.setitem(sys.modules, "resource", resource)
    monkeypatch.setattr(sys, "platform", "linux")
    sandbox.limit_memory()
    monkeypatch.setattr(sys, "platform", "win32")
    sandbox.limit_memory()
    assert limits == [(9, (sandbox.MAX_MEMORY_BYTES, sandbox.MAX_MEMORY_BYTES))]


def _show_secret(_kind: str, _data: bytes, sender: Connection) -> None:
    sandbox.lock_down()
    found = os.environ.get("LLM_API_KEY", "nothing")
    block = {"anchor": "a", "location": "b", "kind": "text", "text": found}
    sender.send_bytes(json.dumps({"blocks": [block]}).encode())


def test_the_child_forgets_the_parents_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "a-made-up-key")
    monkeypatch.setattr(sandbox, "run_child", _show_secret)
    assert extract_safely(FileKind.PDF, b"").blocks[0].text == "nothing"


def test_locking_down_clears_the_environment_and_limits_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = {"LLM_API_KEY": "a-made-up-key"}
    limited: list[bool] = []
    monkeypatch.setattr(os, "environ", environment)
    monkeypatch.setattr(sandbox, "limit_memory", lambda: limited.append(True))
    sandbox.lock_down()
    assert (environment, limited) == ({}, [True])
