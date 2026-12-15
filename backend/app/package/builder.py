"""Building the one frozen package both evaluators receive (FR-06, BR-02, SEC-11, SEC-13).

Each piece of text goes through the same steps, in this order:
1. clean it, so hidden characters are gone;
2. scan it for injection phrases, both as it was and cleaned: an invisible character can stand
   between words or inside one. All sources are scanned as one text, before they are split, so a
   phrase cannot hide across two pages, units or files;
3. remove identifiers, but keep links, so that references can be judged;
4. split it into evidence units of at most ``MAX_UNIT_CHARS`` characters.

Units come in a fixed order: the form, the files in upload order, the README, the file tree. If
they do not all fit, whole units are dropped from the end and recorded.

The builder is pure: the same inputs always give the same package and therefore the same hash. It
returns no package if there is nothing a judge would call evidence (TC-05). Anything missing is
listed in ``issues``, and any issue later sends the result to a judge.
"""

from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Final

from app.guard.cleaning import clean
from app.guard.injection import scan
from app.guard.links import decoded
from app.guard.redaction import Identity, Redactor
from app.intake.extract import Block, Unreadable
from app.intake.extract.markdown import read_markdown
from app.package.models import EvidenceUnit, FrozenPackage, TruncationRecord
from app.verification.gates import has_text
from app.verification.models import Rubric

MAX_UNIT_CHARS: Final = 1_500
TRUNCATED: Final = "TRUNCATED"
MOSTLY_IMAGES: Final = "MOSTLY_IMAGES"
_BOUNDARIES: Final = ("\n\n", "\n", ". ", " ")
# A form, a list of file names or hidden text alone is not evidence that someone built something.
_EVIDENCE_KINDS: Final = frozenset({"text", "notes", "readme"})


@dataclass(frozen=True, slots=True)
class ProjectForm:
    """What the team typed in (FR-04). The repository is read separately, and the address of the
    demo is left out, because the evaluators cannot open it.
    """

    title: str
    abstract: str
    alignment: str
    technologies: str


@dataclass(frozen=True, slots=True)
class ReadFile:
    """One uploaded file: its text, or why it could not be read."""

    blocks: tuple[Block, ...] = ()
    problem: Unreadable | None = None
    mostly_images: bool = False


@dataclass(frozen=True, slots=True)
class Repository:
    """The public GitHub repository, or why it could not be read (BD-15)."""

    readme: str = ""
    file_tree: tuple[str, ...] = ()
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class PackageInputs:
    problem_statement: str
    rubric: Rubric
    prompt_version: str
    form: ProjectForm
    files: tuple[ReadFile, ...]
    repository: Repository | None
    identity: Identity = field(repr=False)
    max_chars: int


@dataclass(frozen=True, slots=True)
class BuiltPackage:
    """``package`` is None if the submission is UNSUPPORTED."""

    package: FrozenPackage | None
    issues: tuple[str, ...]
    hidden_characters: int
    redactions: Mapping[str, int]


def split_text(text: str, limit: int = MAX_UNIT_CHARS) -> list[str]:
    """Split at a paragraph, line, sentence or word in the second half of each piece."""
    parts = []
    rest = text.strip()
    while len(rest) > limit:
        cut = limit
        for boundary in _BOUNDARIES:
            found = rest.rfind(boundary, limit // 2, limit + 1)
            if found > 0:
                cut = min(found + len(boundary), limit)
                break
        parts.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return [part for part in (*parts, rest) if part]


def _sources(inputs: PackageInputs) -> Iterator[tuple[str, Block]]:
    """Every block with the label of its source, in the order of the package."""
    form = inputs.form
    for anchor, location, text in (
        ("title", "title", form.title),
        ("abstract", "abstract", form.abstract),
        ("alignment", "problem alignment", form.alignment),
        ("tech", "technologies", form.technologies),
    ):
        yield "FORM", Block(anchor, location, "form", text)
    for number, file in enumerate(inputs.files, start=1):
        for block in file.blocks:
            yield f"F{number}", block
    if inputs.repository is not None:
        for block in read_markdown(inputs.repository.readme, kind="readme"):
            yield "README", block
        tree = "\n".join(inputs.repository.file_tree)
        yield "TREE", Block("t1", "file tree", "file_tree", tree)


def _fit(
    units: list[EvidenceUnit], max_chars: int
) -> tuple[tuple[EvidenceUnit, ...], TruncationRecord]:
    """Keep units from the start until one does not fit. Drop that one and all after it."""
    kept_chars = 0
    kept = 0
    for unit in units:
        if kept_chars + len(unit.text) > max_chars:
            break
        kept_chars += len(unit.text)
        kept += 1
    record = TruncationRecord(
        truncated=kept < len(units),
        original_chars=sum(len(unit.text) for unit in units),
        kept_chars=kept_chars,
        dropped_unit_ids=tuple(unit.unit_id for unit in units[kept:]),
    )
    return tuple(units[:kept]), record


def _issues(inputs: PackageInputs, truncation: TruncationRecord) -> tuple[str, ...]:
    found = []
    for number, file in enumerate(inputs.files, start=1):
        if file.problem is not None:
            found.append(f"F{number}:{file.problem.value}")
        elif file.mostly_images:
            found.append(f"F{number}:{MOSTLY_IMAGES}")
    if inputs.repository is not None and inputs.repository.problem is not None:
        found.append(f"REPOSITORY:{inputs.repository.problem}")
    if truncation.truncated:
        found.append(TRUNCATED)
    return tuple(found)


def build_package(inputs: PackageInputs) -> BuiltPackage:
    redactor = Redactor(inputs.identity)
    redactions: Counter[str] = Counter()
    hidden_characters = 0
    raw: list[str] = []
    readable: list[str] = []
    smuggled: list[str] = []
    units: list[EvidenceUnit] = []

    def redact(text: str) -> str:
        redacted, counts = redactor.redact(text)
        redactions.update(counts)
        return redacted

    for label, block in _sources(inputs):
        cleaned = clean(block.text)
        hidden_characters += cleaned.hidden_characters
        raw.append(block.text)
        readable.append(cleaned.text)
        smuggled.append(cleaned.smuggled)
        units += [
            EvidenceUnit(
                unit_id=f"{label}:{block.anchor}:{number}",
                source_file=label,
                location=block.location,
                kind=block.kind,
                text=part,
            )
            for number, part in enumerate(split_text(redact(cleaned.text)), start=1)
        ]

    kept, truncation = _fit(units, inputs.max_chars)
    has_evidence = any(unit.kind in _EVIDENCE_KINDS and has_text(unit.text) for unit in kept)
    package = None
    if has_evidence:
        package = FrozenPackage(
            problem_statement=redact(clean(inputs.problem_statement).text),
            rubric=inputs.rubric,
            prompt_version=inputs.prompt_version,
            units=kept,
            truncation=truncation,
            prescan_flags=scan(
                # The last one finds a phrase written as ignore%20previous%20instructions.
                ["\n".join(raw), "\n".join(readable), "\n".join(smuggled), decoded("\n".join(raw))]
            ),
        )
    return BuiltPackage(
        package=package,
        issues=_issues(inputs, truncation),
        hidden_characters=hidden_characters,
        redactions=dict(redactions),
    )
