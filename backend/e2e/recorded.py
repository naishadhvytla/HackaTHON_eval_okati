"""Evaluators that repeat the recorded answers of the demo pack in ``demo/answers``.

They find the project by its title, read the same prompt as the real ones, and give the answer
exactly as it is in the file. A file with ``failure`` stands for an evaluator that never answers.
"""

import csv
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from app.evaluation.adapters import CallResult, EvaluatorAdapter, EvaluatorCallError
from app.evaluation.prompts import Message
from app.verification.outcomes import FailureKind
from e2e.evaluators import title_of

DEMO = Path(__file__).resolve().parents[2] / "demo"


@dataclass(frozen=True)
class RecordedEvaluator:
    model: str
    answers: Mapping[str, str]
    """From the title of the project to the text of the file."""
    otherwise: EvaluatorAdapter | None = None
    """Who answers if nothing is recorded."""

    async def call(self, messages: list[Message]) -> CallResult:
        prompt = messages[-1]["content"]
        raw = self.answers.get(title_of(prompt))
        if raw is None and self.otherwise is not None:
            return await self.otherwise.call(messages)
        if raw is None:
            raise EvaluatorCallError(FailureKind.CLIENT_ERROR, "nothing is recorded for this")
        content = json.loads(raw)
        if "failure" in content:
            raise EvaluatorCallError(FailureKind(content["failure"]), "recorded")
        return CallResult(
            raw_text=raw,
            reported_model=self.model,
            prompt_tokens=len(prompt) // 4,
            completion_tokens=len(raw) // 4,
            mode="json_schema",
            finish_reason="stop",
        )


def recorded_evaluators(folder: Path = DEMO) -> tuple[RecordedEvaluator, RecordedEvaluator]:
    with (folder / "submissions.csv").open(encoding="utf-8", newline="") as file:
        titles = {row["row"]: row["title"] for row in csv.DictReader(file)}
    if len(set(titles.values())) < len(titles):
        msg = "two projects have the same title, so their answers cannot be told apart"
        raise ValueError(msg)

    def evaluator(name: str) -> RecordedEvaluator:
        paths = (
            (folder / "answers" / f"{row}.{name}.json", title) for row, title in titles.items()
        )
        return RecordedEvaluator(
            f"recorded-{name.lower()}",
            {title: path.read_text(encoding="utf-8") for path, title in paths if path.is_file()},
        )

    return evaluator("A"), evaluator("B")
