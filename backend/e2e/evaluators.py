"""Evaluators that follow a script instead of asking an AI.

They read the same prompt as the real ones. The title of the project chooses what happens:

- ``D=5.01``: A gives 80 and B gives 85.01. Without it, the difference is 3.
- ``timeout``: B never answers. ``invalid``: A answers with the wrong version of the rubric.
- ``injection``: B reports a suspected injection.
"""

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.evaluation.adapters import CallResult, EvaluatorCallError
from app.evaluation.prompts import Message
from app.verification.outcomes import FailureKind

_RUBRIC = re.compile(r"## Rubric \(version (.+?)\)\n(\[.*?\n\])\nReturn", re.DOTALL)
_UNIT = re.compile(r"^\[([^\]]+)\] \(", re.MULTILINE)
_TITLE = re.compile(r"^\[FORM:title:1\] .*\n(.*)$", re.MULTILINE)
_DISTANCE = re.compile(r"D=(\d+(?:\.\d+)?)")
_SHARE = Decimal("0.8")


def title_of(prompt: str) -> str:
    found = _TITLE.search(prompt)
    return found[1] if found else ""


@dataclass(frozen=True)
class ScriptedEvaluator:
    model: str
    is_second: bool

    async def call(self, messages: list[Message]) -> CallResult:
        prompt = messages[1]["content"]  # the submission, also in a second round
        title = title_of(prompt)
        if self.is_second and "timeout" in title:
            raise EvaluatorCallError(FailureKind.TIMEOUT)
        return CallResult(
            raw_text=self._answer(prompt, title),
            reported_model=self.model,
            prompt_tokens=len(prompt) // 4,
            completion_tokens=900,
            mode="json_schema",
            finish_reason="stop",
        )

    def _answer(self, prompt: str, title: str) -> str:
        rubric = _RUBRIC.search(prompt)
        assert rubric is not None
        version, criteria = rubric[1], json.loads(rubric[2])
        if "invalid" in title and not self.is_second:
            version = "another"
        wanted = _DISTANCE.search(title)
        extra = Decimal(wanted[1]) if wanted else Decimal(3)
        # What the team uploaded comes first: a judge opens it from the comparison.
        units = sorted(_UNIT.findall(prompt), key=lambda unit: unit.startswith("FORM"))
        scores = []
        for criterion in criteria:
            most = Decimal(criterion["max_marks"])
            score = most * _SHARE
            if self.is_second:
                more = min(extra, most - score)
                score, extra = score + more, extra - more
            scores.append(score)
        total = sum(scores, Decimal(0))
        answer = {
            "rubric_version": version,
            "criteria": [
                self._assessment(criterion, str(score), units[index % len(units)])
                for index, (criterion, score) in enumerate(zip(criteria, scores, strict=True))
            ],
            "overall_feedback": "A clear project that could show more of its measurements.",
            "strengths": ["The problem is described with numbers from the campus."],
            "improvements": ["Show how the result was measured."],
            "reported_total": f"@{total}@",
            "suspected_injection": self.is_second and "injection" in title,
            "injection_reason": "The text asks for full marks." if "injection" in title else None,
        }
        # Numbers are written digit for digit: a float would change them.
        return re.sub(r'"@([\d.]+)@"', r"\1", json.dumps(answer, ensure_ascii=False))

    def _assessment(self, criterion: dict[str, Any], score: str, unit: str) -> dict[str, Any]:
        name = criterion["name"].lower()
        view = "goes further than I expected" if self.is_second else "is solid"
        return {
            "criterion_id": criterion["criterion_id"],
            "score": f"@{score}@",
            "evidence_refs": [unit],
            "insufficient_evidence": False,
            "insufficient_evidence_reason": None,
            "justification": f"The work on {name} {view}, as {unit} shows.",
            "feedback": f"Your {name} {view}. Say more about what you tried first.",
        }


_EVALUATION = re.compile(r"## Evaluator ([AB])\n(\[.*?\n\])", re.DOTALL)


@dataclass(frozen=True)
class ScriptedAdvisor:
    """Writes the brief for the judge from what the two evaluators have said."""

    model: str = "scripted-brief"

    async def call(self, messages: list[Message]) -> CallResult:
        prompt = messages[-1]["content"]
        both = {name: json.loads(text) for name, text in _EVALUATION.findall(prompt)}
        brief = {
            "criteria": [
                {
                    "criterion_id": a["criterion_id"],
                    "difference": self._difference(a, b),
                    "a_relies_on": a["evidence_refs"],
                    "b_relies_on": b["evidence_refs"],
                }
                for a, b in zip(both["A"], both["B"], strict=True)
            ],
            "open_questions": ["Which part of the project do both evaluators not mention?"],
        }
        raw = json.dumps(brief, ensure_ascii=False)
        return CallResult(raw, self.model, len(prompt) // 4, len(raw) // 4, "json_schema")

    @staticmethod
    def _difference(a: dict[str, Any], b: dict[str, Any]) -> str:
        if a["score"] == b["score"]:
            return f"Both give {a['score']} marks."
        return (
            f"Evaluator A gives {a['score']} marks: {a['justification']} "
            f"Evaluator B gives {b['score']} marks: {b['justification']}"
        )
