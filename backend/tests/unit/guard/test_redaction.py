"""Removing identifiers before anything is sent to a provider (FR-06(c), SEC-13, DEC-17)."""

import time
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.guard.redaction import Identity, Redactor

TEAM = Identity(
    people=("Asha Rao", "Mark O'Neil", "S. Kumaravel", "Li Wei", "Grace"),
    teams=("Campus Queue",),
    colleges=("St. Xavier's College",),
    accounts=("asha-codes",),
)


def redact(text: str, identity: Identity = TEAM) -> str:
    return Redactor(identity).redact(text)[0]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Built by Asha Rao.", "Built by [PERSON]."),
        ("ASHA RAO, asha rao and Rao, Asha", "[PERSON], [PERSON] and [PERSON]"),
        ("asharao, asha_rao99 and asha.rao", "[PERSON], [PERSON]99 and [PERSON]"),
        ("Asha wrote src/asha/main.py", "[PERSON] wrote src/[PERSON]/main.py"),
        ("Asha\nRao", "[PERSON]"),
        ("Thanks to Kumaravel and Mr. Rao", "Thanks to [PERSON] and Mr. [PERSON]"),
        ("Li Wei and Wei", "[PERSON] and [PERSON]"),
        ("Campus Queue, campus-queue, CampusQueue", "[TEAM], [TEAM], [TEAM]"),
        ("St Xavier's College, st. xaviers college", "[COLLEGE], [COLLEGE]"),
        ("by asha-codes", "by [ACCOUNT]"),
    ],
)
def test_known_identifiers_are_removed_however_they_are_written(before: str, after: str) -> None:
    assert redact(before) == after


@pytest.mark.parametrize(
    "text",
    [
        "Students mark their order and wait with grace.",  # "Mark" and "Grace" are also words
        "The client list grew.",  # "Li" alone is too short to look for
        "The sharaora method and ashaway are other words.",
        "Campus food queues are long.",
    ],
)
def test_ordinary_words_are_left_alone(text: str) -> None:
    assert redact(text) == text


def test_a_name_that_is_also_a_word_is_removed_when_it_is_written_as_a_name() -> None:
    identity = Identity(people=("Ram Kumar", "Dev Patel", "Grace"))
    before = "Ram, Dev and Grace run it on the dev server with 16 GB RAM. By RAM KUMAR."
    after = "[PERSON], [PERSON] and [PERSON] run it on the dev server with 16 GB RAM. By [PERSON]."
    assert redact(before, identity) == after


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("Mail x.y+z@mail.example.ac.in now", "Mail [EMAIL] now"),
        ("x [at] example [dot] com", "[EMAIL]"),
        ("x (at) example.com", "[EMAIL]"),
        ("See https://github.com/someone/repo?tab=1, then", "See [URL], then"),
        ("(www.example.org)", "([URL])"),
        ("linkedin.com/in/someone", "[URL]"),
        ("Call +91 98765 43210 today", "Call [PHONE] today"),
        ("9876543210, 98765-43210, (044) 555-0199", "[PHONE], [PHONE], [PHONE]"),
        ("(212) 555-0199 or 212-555-0199", "[PHONE] or [PHONE]"),
        ("+1-212-555-0199", "[PHONE]"),
        ("09876543210 or (022) 2345 6789", "[PHONE] or [PHONE]"),
        ("022-2345-6789", "[PHONE]"),
        ("me.github.io/cv and linkedin.com/in/me", "[URL] and [URL]"),
    ],
)
def test_contact_details_are_removed_by_pattern(before: str, after: str) -> None:
    assert redact(before, Identity()) == after


@pytest.mark.parametrize(
    "text",
    [
        "Accuracy: 0.85 0.90 0.92 0.95 over 2026-12-14 to 2026-12-15",
        "We handled 1200000 orders at 192.168.10.12:8080 in 1765800000 ms",
        "Uses Node.js, socket.io and @app.route in v2.10.3",
        "a/b testing, and/or, 3/4 of users",
        "Built with Node.js/Express and Vue.js/Nuxt; see os.path/join and main.py/run",
        "Pinned numpy@1.26.0 and lodash@4.17.21",
        "The model has 7500000000 parameters",
    ],
)
def test_measurements_and_code_are_not_mistaken_for_contact_details(text: str) -> None:
    assert redact(text, Identity()) == text


def test_only_counts_are_reported_never_the_values() -> None:
    redactor = Redactor(TEAM)
    _, counts = redactor.redact("Asha Rao and Grace of Campus Queue: a@b.co")
    assert counts == {"PERSON": 2, "TEAM": 1, "EMAIL": 1}
    assert "Asha" not in repr(redactor)
    assert "Asha" not in repr(TEAM)


@pytest.mark.parametrize("name", ["आशा राव", "ஆஷா ராவ்", "José Álvarez", "Zoë"])
def test_names_in_any_script_are_removed_completely(name: str) -> None:
    identity = Identity(people=(name,))
    first = name.split(maxsplit=1)[0]
    assert redact(f"({name}) ({first}).", identity) == "([PERSON]) ([PERSON])."


def test_a_name_is_found_however_its_accents_are_stored() -> None:
    decomposed = unicodedata.normalize("NFD", "José Álvarez")
    assert redact("by José Álvarez", Identity(people=(decomposed,))) == "by [PERSON]"


def test_a_name_that_equals_a_label_does_not_damage_the_labels() -> None:
    identity = Identity(people=("Person Url",), teams=("Team",))
    assert redact("Person Url leads Team, see https://x.test", identity) == (
        "[PERSON] leads [TEAM], see [URL]"
    )


def test_blank_and_tiny_identifiers_are_ignored() -> None:
    identity = Identity(people=("", "  ", "X", "."), teams=("AI", ""), colleges=("-",))
    text = "AI helps X and Y. - ."
    assert redact(text, identity) == text


def test_hostile_text_cannot_make_redaction_slow() -> None:
    started = time.monotonic()
    for text in ("a" * 300_000, "a." * 150_000, "9 " * 150_000, "www." * 75_000, "Asha " * 60_000):
        redact(text)
    assert time.monotonic() - started < 10


LETTERS = st.text(alphabet="bcdfghjklmnpqrstvwxz", min_size=4, max_size=10)


@given(first=LETTERS, last=LETTERS, around=st.text(max_size=30), case=st.sampled_from("lut"))
def test_no_spelling_of_a_known_name_survives(
    first: str, last: str, around: str, case: str
) -> None:
    spell = {"l": str.lower, "u": str.upper, "t": str.title}[case]
    identity = Identity(people=(f"{first.title()} {last.title()}",))
    text = redact(f"{around} {spell(first)} {spell(last)} / {spell(last)}_{spell(first)}", identity)
    left = text.casefold().removeprefix(around.casefold())
    assert first not in left
    assert last not in left
