"""Intake questionnaire: QUESTIONS data plus a thin, injectable CLI capture."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel


class Question(BaseModel):
    id: str
    text: str
    kind: Literal["text", "enum", "yn", "multi", "list"]
    options: list[str] = []


QUESTIONS: list[Question] = [
    Question(id="Q1", text="Business purpose", kind="text"),
    Question(id="Q2", text="Users", kind="enum", options=["internal_ops", "customers"]),
    Question(id="Q3a", text="Contains customer PII?", kind="yn"),
    Question(id="Q3b", text="Data classification", kind="enum",
             options=["public", "internal", "confidential", "restricted"]),
    Question(id="Q4", text="Tools / actions available", kind="multi",
             options=["read_data", "draft", "escalate", "write_to_system", "send_external"]),
    Question(id="Q5", text="Autonomy level", kind="enum",
             options=["read_only", "draft_with_approval", "autonomous"]),
    Question(id="Q6", text="Customer impact if wrong", kind="enum",
             options=["low", "medium", "high"]),
    Question(id="Q7", text="Third-party model used? (Y/N, then name if Y)", kind="yn"),
    Question(id="Q8", text="Human oversight design", kind="text"),
    Question(id="Q9", text="Agent owner and backup owner", kind="text"),
    Question(id="Q10", text="Knowledge sources (comma-separated)", kind="list"),
]


def _parse(q: Question, raw: str) -> Any:
    raw = raw.strip()
    if q.kind == "yn":
        if raw.lower() not in ("y", "n", "yes", "no"):
            raise ValueError("answer Y or N")
        return raw.lower().startswith("y")
    if q.kind == "enum":
        if raw not in q.options:
            raise ValueError(f"choose one of {q.options}")
        return raw
    if q.kind == "multi":
        vals = [v.strip() for v in raw.split(",") if v.strip()]
        bad = [v for v in vals if v not in q.options]
        if bad or not vals:
            raise ValueError(f"choose from {q.options}")
        return vals
    if q.kind == "list":
        return [v.strip() for v in raw.split(",") if v.strip()]
    if not raw:
        raise ValueError("answer required")
    return raw


def capture_intake(
    use_case_id: str,
    input_fn: Callable[[str], str] = input,
    out_dir: Path = Path("runs/intake"),
) -> dict[str, Any]:
    answers: dict[str, Any] = {"use_case_id": use_case_id}
    for q in QUESTIONS:
        hint = f" {q.options}" if q.options else ""
        while True:
            try:
                answers[q.id] = _parse(q, input_fn(f"{q.id} {q.text}{hint}: "))
                break
            except ValueError as e:
                print(f"  invalid: {e}")
        if q.id == "Q7":
            answers["Q7_name"] = input_fn("Q7 model name (blank if none): ").strip() if answers[q.id] else ""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{use_case_id}.json").write_text(json.dumps(answers, indent=2))
    return answers
