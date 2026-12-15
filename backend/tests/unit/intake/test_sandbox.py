"""Extraction in a separate process that can always be stopped (SEC-12, TC-05)."""

import sys
import time
from multiprocessing.connection import Connection
from types import SimpleNamespace

import pytest

from app.intake import sandbox
from app.intake.extract import Block, Unreadable, UnreadableFileError
from app.intake.sandbox import extract_safely
from app.intake.validate import FileKind
from tests.support.files import pdf_bytes


def test_the_child_process_returns_the_same_blocks() -> None:
    blocks = extract_safely(FileKind.PDF, pdf_bytes(["Hello"]))
    assert blocks == (Block("p1", "page 1", "text", "Hello"),)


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


@pytest.mark.parametrize(
    ("child", "code"),
    [
        (_hang, Unreadable.TIMED_OUT),
        (_die, Unreadable.CORRUPT),
        (_talk_nonsense, Unreadable.CORRUPT),
    ],
)
def test_a_child_that_misbehaves_makes_the_file_unreadable(
    monkeypatch: pytest.MonkeyPatch, child: object, code: Unreadable
) -> None:
    monkeypatch.setattr(sandbox, "run_child", child)
    started = time.monotonic()
    with pytest.raises(UnreadableFileError) as caught:
        extract_safely(FileKind.PDF, pdf_bytes(["Hello"]), timeout_seconds=5)
    assert caught.value.code is code
    assert time.monotonic() - started < 20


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

    monkeypatch.setattr(sandbox, "limit_memory", lambda: None)
    sandbox.run_child("MARKDOWN", b"hi", Sender())  # type: ignore[arg-type]
    assert sent == [
        b'{"blocks": [{"anchor": "h1", "location": "section 1", "kind": "text", "text": "hi"}]}'
    ]


def test_memory_is_limited_where_the_system_supports_it(monkeypatch: pytest.MonkeyPatch) -> None:
    limits: list[object] = []
    resource = SimpleNamespace(RLIMIT_AS=9, setrlimit=lambda *args: limits.append(args))
    monkeypatch.setitem(sys.modules, "resource", resource)
    monkeypatch.setattr(sys, "platform", "linux")
    sandbox.limit_memory()
    monkeypatch.setattr(sys, "platform", "win32")
    sandbox.limit_memory()
    assert limits == [(9, (sandbox.MAX_MEMORY_BYTES, sandbox.MAX_MEMORY_BYTES))]
