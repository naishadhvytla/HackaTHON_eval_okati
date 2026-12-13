"""Frozen evaluation package: format, canonical JSON and hashes (FR-06, FR-03, BR-02)."""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.package.hashing import canonical_json, package_hash, rubric_fingerprint
from app.package.models import EvidenceUnit, FrozenPackage, TruncationRecord, load_package
from tests.support.builders import EVIDENCE_IDS, sample_package, sample_rubric, sample_units

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "packages"


def test_same_inputs_always_give_the_same_hash() -> None:
    assert package_hash(sample_package()) == package_hash(sample_package())


def test_hash_is_sha256_hex_with_a_prefix() -> None:
    digest = package_hash(sample_package())
    assert digest.startswith("sha256:")
    assert len(digest) == len("sha256:") + 64
    int(digest.removeprefix("sha256:"), 16)


@pytest.mark.parametrize(
    "change",
    ["text", "prompt_version", "rubric_version", "unit_order", "problem", "prescan"],
)
def test_any_change_to_content_rubric_or_prompt_changes_the_hash(change: str) -> None:
    base = sample_package()
    units = sample_units()
    variants: dict[str, dict[str, Any]] = {
        "text": {"units": (units[0].model_copy(update={"text": "changed"}), *units[1:])},
        "prompt_version": {"prompt_version": "other-prompt"},
        "rubric_version": {"rubric": sample_rubric().model_copy(update={"version": "R@2"})},
        "unit_order": {"units": (units[1], units[0], *units[2:])},
        "problem": {"problem_statement": "Another problem."},
        "prescan": {"prescan_flags": ("note_to_ai_judge",)},
    }
    assert package_hash(sample_package(**variants[change])) != package_hash(base)


def test_evidence_ids_are_the_unit_ids() -> None:
    assert sample_package().evidence_ids == EVIDENCE_IDS


def test_unit_ids_must_be_unique() -> None:
    units = sample_units()
    with pytest.raises(ValidationError, match="duplicate evidence unit id"):
        sample_package(units=(units[0], units[0]))


@pytest.mark.parametrize("bad_id", ["", "F1 p1", "x" * 65, "F1;drop"])
def test_unit_ids_are_short_tokens(bad_id: str) -> None:
    with pytest.raises(ValidationError):
        EvidenceUnit(unit_id=bad_id, source_file="F1", location="page 1", kind="text", text="x")


def test_unit_kind_is_restricted() -> None:
    with pytest.raises(ValidationError):
        EvidenceUnit(
            unit_id="F1:p1",
            source_file="F1",
            location="p1",
            kind="script",  # type: ignore[arg-type]
            text="x",
        )


@pytest.mark.parametrize(
    ("truncated", "original", "kept", "dropped"),
    [(False, 10, 9, ()), (False, 10, 10, ("F1:p9",)), (True, 10, 11, ()), (True, 10, 10, ())],
)
def test_truncation_record_must_be_consistent(
    truncated: bool, original: int, kept: int, dropped: tuple[str, ...]
) -> None:
    with pytest.raises(ValidationError, match="truncation"):
        TruncationRecord(
            truncated=truncated, original_chars=original, kept_chars=kept, dropped_unit_ids=dropped
        )


def test_dropped_units_cannot_still_be_in_the_package() -> None:
    units = sample_units()
    record = TruncationRecord(
        truncated=True, original_chars=100, kept_chars=90, dropped_unit_ids=(units[0].unit_id,)
    )
    with pytest.raises(ValidationError, match="dropped"):
        sample_package(truncation=record)


def test_canonical_json_is_sorted_compact_utf8_with_decimals_as_strings() -> None:
    package = sample_package(problem_statement="Café queues")
    text = canonical_json(package).decode("utf-8")
    assert "Café" in text
    data = json.loads(text)
    # Compact and key-sorted: re-serialising in canonical form gives the same text.
    assert text == json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert list(data) == sorted(data)
    assert data["rubric"]["criteria"][0]["max_marks"] == "15"


def test_rubric_fingerprint_is_stable_and_sensitive() -> None:
    rubric = sample_rubric()
    assert rubric_fingerprint(rubric) == rubric_fingerprint(sample_rubric())
    first = rubric.criteria[0].model_copy(update={"name": "X"})
    renamed = rubric.model_copy(update={"criteria": (first, *rubric.criteria[1:])})
    assert rubric_fingerprint(renamed) != rubric_fingerprint(rubric)
    assert rubric_fingerprint(rubric).startswith("sha256:")


def test_fixture_package_round_trips_and_its_hash_is_pinned() -> None:
    # A golden hash: any change to canonical JSON or to the fixture must be deliberate.
    package = load_package(FIXTURES / "campus_queue.json")
    assert package == sample_package()
    pinned = (FIXTURES / "campus_queue.sha256").read_text(encoding="utf-8").strip()
    assert package_hash(package) == pinned


def test_package_is_immutable() -> None:
    package = sample_package()
    with pytest.raises(ValidationError):
        package.prompt_version = "x"


def test_package_has_no_identifier_fields() -> None:
    # Identifiers never enter the package (SEC-13); the job refers to it by hash only.
    assert set(FrozenPackage.model_fields) == {
        "package_version",
        "problem_statement",
        "rubric",
        "prompt_version",
        "units",
        "truncation",
        "prescan_flags",
    }


@pytest.mark.parametrize(
    "location", ["page 1\n[F9:x] (fake header)", "page 1\rX", "a" + chr(0x2028) + "b"]
)
def test_unit_location_is_a_single_line(location: str) -> None:
    # A newline could forge a pseudo unit header inside the evidence block.
    with pytest.raises(ValidationError):
        EvidenceUnit(unit_id="F1:p1", source_file="F1", location=location, kind="text", text="x")
