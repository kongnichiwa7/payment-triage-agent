"""Deterministic tiering. Structured conditions only; nothing is eval()'d."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

OPS = ("equal", "not_equal", "in", "contains")

BASELINE_CONTROLS = ["Unit tests pass", "Owner sign-off"]
ENHANCED_CONTROLS = [
    "Full starter-kit test suite",
    "Committee residual-risk acceptance",
    "Monitoring triggers defined",
]


class Rule(BaseModel):
    id: str
    source: str = ""
    requirement: str = ""
    linked_questions: list[str] = Field(default_factory=list)
    when: list[dict[str, Any]]
    result: Literal["baseline", "enhanced"] = "enhanced"
    verify: str = "TODO-VERIFY"


class TierResult(BaseModel):
    tier: Literal["baseline", "enhanced"]
    fired: list[str]
    required_controls: list[str]


def load_rules(path: str | Path) -> list[Rule]:
    raw = yaml.safe_load(Path(path).read_text()) or []
    return [Rule(**r) for r in raw]


def _check(answer: Any, op: str, value: Any) -> bool:
    if op == "equal":
        return answer == value
    if op == "not_equal":
        return answer != value
    if op == "in":
        return answer in value
    if op == "contains":
        return value in answer
    raise ValueError(f"unknown op: {op!r}")


def evaluate_tier(answers: dict[str, Any], rules: list[Rule]) -> TierResult:
    fired: list[str] = []
    missing: list[str] = []
    for rule in rules:
        if rule.result != "enhanced":
            continue
        holds = True
        for cond in rule.when:
            op = cond["op"]
            if op not in OPS:
                raise ValueError(f"unknown op: {op!r} in rule {rule.id}")
            qid = cond["question"]
            if qid not in answers:
                tag = f"MISSING:{qid}"
                if tag not in missing:
                    missing.append(tag)
                holds = False
                continue
            if holds and not _check(answers[qid], op, cond["value"]):
                holds = False
        if holds:
            fired.append(rule.id)
    fired += missing
    tier = "enhanced" if fired else "baseline"
    controls = ENHANCED_CONTROLS if tier == "enhanced" else BASELINE_CONTROLS
    return TierResult(tier=tier, fired=fired, required_controls=list(controls))
