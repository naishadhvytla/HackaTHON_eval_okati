"""Removing identifiers before anything is sent to a provider (FR-06(c), SEC-13, DEC-17)."""

import time
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.guard.links import college_sites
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
        ("Call +91 98765 43210 today", "Call [PHONE] today"),
        ("9876543210, 98765-43210, (044) 555-0199", "[PHONE], [PHONE], [PHONE]"),
        ("(212) 555-0199 or 212-555-0199", "[PHONE] or [PHONE]"),
        ("+1-212-555-0199", "[PHONE]"),
        ("09876543210 or (022) 2345 6789", "[PHONE] or [PHONE]"),
        ("022-2345-6789", "[PHONE]"),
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


# ---------------------------------------------------------------- links
@pytest.mark.parametrize(
    "link",
    [
        "https://arxiv.org/abs/1706.03762",
        "https://doi.org/10.1145/3292500.3330701",
        "https://github.com/tensorflow/tensorflow",
        "https://cs.stanford.edu/people/karpathy/",
        "https://en.wikipedia.org/wiki/Queueing_theory",
        "www.python.org",
        "docs.docker.com/compose",
        "http://localhost:8000/docs",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://leetcode.com/problems/two-sum",
        "arXiv.org/abs/1706.03762",
        "Fig.in/out",  # ordinary text that looks like a link
        "https://medium.com/@someone/how-queues-work-1a2b",
    ],
)
def test_a_reference_stays_so_its_relevance_can_be_judged(link: str) -> None:
    assert redact(f"See {link}, which helped.") == f"See {link}, which helped."


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("https://github.com/asha-codes/campus-queue", "https://github.com/[ACCOUNT]/[TEAM]"),
        ("https://campus-queue.vercel.app/demo", "https://[TEAM].vercel.app/demo"),
        ("https://asha-codes.github.io", "https://[ACCOUNT].github.io"),
        ("https://asharao.dev/cv", "https://[PERSON].dev/cv"),
        ("https://x.test/asha%20rao/report.pdf", "https://x.test/[PERSON]/report.pdf"),
        ("https://x.test/a@b.co/inbox", "https://x.test/[EMAIL]/inbox"),
        ("https://x.test/asha/café@v1,2;x=3", "https://x.test/[PERSON]/café@v1,2;x=3"),
        ("https://x.test/asha%2520rao/a", "https://x.test/[PERSON]/a"),  # encoded twice
        ("https://x.test/view?id=asha-rao", "https://x.test/view?id=[PERSON]"),
        ("https://x.test/%EF%BD%81sha-rao/demo", "https://x.test/[PERSON]/demo"),  # full-width a
        ("https://x.test/%EF%BD%81%EF%BD%93%EF%BD%88%EF%BD%81", "https://x.test/[PERSON]"),
        ("https://x.test/call/9876543210", "https://x.test/call/[PHONE]"),
    ],
)
def test_only_the_identifying_part_of_a_link_is_removed(before: str, after: str) -> None:
    assert redact(before) == after


@pytest.mark.parametrize(
    "link",
    [
        "https://www.linkedin.com/in/someone",
        "linkedin.com/in/someone",
        "https://in.linkedin.com/in/someone",
        "https://x.com/someone/status/1",
        "https://github.com/someone",
        "https://medium.com/@someone",
        "https://kaggle.com/someone",
        "https://leetcode.com/u/someone",
        "https://www.hackerrank.com/profile/someone",
        "https://linkedin.com./in/someone",
        "https://github.com\\someone",  # browsers read a backslash as a slash
        "https://github.com/./someone",
        "https://github.com/%2e/someone",
        "https://github.com/;x/someone",
        "https://stackoverflow.com/users/12/someone",
        "https://www.researchgate.net/profile/Some-One",
        "https://web.archive.org/web/2020/github.com/someone",
        "https://web.archive.org/web/2020/https://linkedin.com/in/someone",
        "https://x.test/go/https%3A%2F%2Fgithub.com%2Fsomeone",
    ],
)
def test_a_link_to_a_person_is_removed_whoever_it_is(link: str) -> None:
    text, counts = Redactor(Identity()).redact(f"By {link}.")
    assert text == "By [PROFILE]."
    assert counts == {"PROFILE": 1}


def test_a_link_to_the_teams_college_is_removed() -> None:
    identity = Identity(sites=("hilltop.edu",))
    before = (
        "https://cs.hilltop.edu/~x, www.hilltop.edu and hilltop.edu, not https://nothilltop.edu/a"
    )
    after = "[COLLEGE], [COLLEGE] and [COLLEGE], not https://nothilltop.edu/a"
    assert redact(before, identity) == after


@pytest.mark.parametrize(
    ("text", "after"),
    [
        ("We study at Hilltop, in HIT.", "We study at [COLLEGE], in [COLLEGE]."),
        ("hilltop students", "[COLLEGE] students"),
        ("a cache hit", "a cache hit"),  # the short form only in capitals
        ("Hit the button", "Hit the button"),
    ],
)
def test_short_forms_of_the_college_are_removed(text: str, after: str) -> None:
    identity = Identity(colleges=("Hilltop Institute of Technology",), sites=("hilltop.edu",))
    assert redact(text, identity) == after


@pytest.mark.parametrize(
    ("identity", "text"),
    [
        (Identity(sites=("vit.ac.in",)), "A ViT model"),  # a vision transformer, not the college
        (Identity(sites=("microsoft.com",)), "Microsoft Azure"),  # a member's employer
        (Identity(colleges=("Rural Academy of Management",)), "8 GB of RAM"),
        (Identity(colleges=("Anna University",)), "AU"),  # too short to mean anything
    ],
)
def test_short_forms_do_not_damage_technical_text(identity: Identity, text: str) -> None:
    assert redact(text, identity) == text


def test_a_short_site_name_is_removed_in_capitals() -> None:
    assert redact("The VIT campus", Identity(sites=("vit.ac.in",))) == "The [COLLEGE] campus"


def test_logins_search_terms_and_tokens_never_leave_with_a_link() -> None:
    before = "https://user:secret@x.test/a/b?token=abc&q=1#me"
    assert redact(before, Identity()) == "https://x.test/a/b"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("https://x.test/hooks/12/AbCdEfGhIjKlMnOpQrStUvWx01", "https://x.test/hooks/12/[KEY]"),
        ("https://x.test/a?id=ghp_aB3aB3aB3aB3aB3aB3aB3", "https://x.test/a?id=ghp_[KEY]"),
        (
            "https://x.test/how-queues-work-1a2b3c4d5e6f",
            "https://x.test/how-queues-work-1a2b3c4d5e6f",
        ),
    ],
)
def test_a_key_inside_a_link_is_removed(before: str, after: str) -> None:
    # A webhook or a shared document opens for anyone who has the address.
    assert redact(before, Identity()) == after


def test_only_a_short_plain_id_is_kept_from_the_search_part() -> None:
    before = "https://x.test/a?id=12&sig=abc&v=" + "k" * 65 + "&doi=10.1/x"
    assert redact(before, Identity()) == "https://x.test/a?id=12&doi=10.1/x"


@pytest.mark.parametrize("link", ["https://x.test:port/a", "https://:80/a", "https://user@/a"])
def test_a_link_that_makes_no_sense_is_removed(link: str) -> None:
    text, counts = Redactor(Identity()).redact(f"See {link} now")
    assert text == "See [URL] now"
    assert counts == {"URL": 1}


def test_a_very_long_link_is_cut() -> None:
    assert redact("https://x.test/" + "a" * 900, Identity()) == "https://x.test/" + "a" * 199


def test_an_encoded_link_cannot_bring_back_hidden_characters() -> None:
    # Decoding is needed to find the name, but what was decoded must not enter the evidence.
    after = redact("https://x.test/asha%20rao/%E2%80%8B%0Aend")
    assert after == "https://x.test/[PERSON]/%0Aend"


@pytest.mark.parametrize(
    ("emails", "sites"),
    [
        (["a@student.hilltop.edu", "b@hilltop.edu"], ("hilltop.edu",)),
        (["a@cse.hilltop.ac.in"], ("hilltop.ac.in",)),
        (["a@gmail.com", "b@outlook.com", "c@yahoo.co.in"], ()),
        (["not an address", "a@localhost", ""], ()),
        (["a@hilltop.edu."], ("hilltop.edu",)),
        (["a@ac.in", "b@.edu", "c@x..edu"], ()),  # "ac.in" would be every college in India
    ],
)
def test_the_college_site_is_found_from_the_members_addresses(
    emails: list[str], sites: tuple[str, ...]
) -> None:
    assert college_sites(emails) == sites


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
        "[PERSON] leads [TEAM], see https://x.test"
    )


def test_blank_and_tiny_identifiers_are_ignored() -> None:
    identity = Identity(people=("", "  ", "X", "."), teams=("AI", ""), colleges=("-",))
    text = "AI helps X and Y. - ."
    assert redact(text, identity) == text


def test_hostile_text_cannot_make_redaction_slow() -> None:
    """A pattern that tries every combination needs minutes for this. The time is the processor
    time of this program, so a busy computer does not matter.
    """
    started = time.process_time()
    for text in ("a" * 300_000, "a." * 150_000, "9 " * 150_000, "www." * 75_000, "Asha " * 60_000):
        redact(text)
    assert time.process_time() - started < 30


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
