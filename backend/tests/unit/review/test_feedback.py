"""What a team may read of an evaluator's feedback (FR-16, DEC-25)."""

import pytest

from app.review.feedback import all_for_team, for_team


@pytest.mark.parametrize(
    ("text", "seen"),
    [
        ("Add tests.", "Add tests."),
        ("Add tests (F1:p2:1, README:s1:2).", "Add tests."),
        ("See F1:p10:s1; it lacks [FORM:title:1] a plan.", "See; it lacks a plan."),
        ("The file tree TREE:t1:1 is tidy", "The file tree is tidy"),
        # These only look similar.
        ("Form: keep it short. F1: your best page.", "Form: keep it short. F1: your best page."),
        ("Press F5 (twice).", "Press F5 (twice)."),
        ("Two\n\nparagraphs stay.", "Two\n\nparagraphs stay."),
        ("<b>bold</b> stays text", "<b>bold</b> stays text"),
        ("hid\u200bden", "hidden"),
        (" \n ", None),
        ("[F1:p1:1]", None),
    ],
)
def test_evidence_ids_are_removed_and_nothing_is_added(text: str, seen: str | None) -> None:
    assert for_team(text) == seen


def test_empty_points_are_left_out() -> None:
    assert all_for_team(["Clear plan", "", "[F1:p1:1]"]) == ["Clear plan"]
