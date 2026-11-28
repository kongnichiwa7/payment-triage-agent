"""Simulated reviewer: applies the written checklist in config/reviewer_rules.yaml.

It sees only the draft, the masked record view, the KB text and the rules. It has no
access to expected labels, so it cannot grade against ground truth.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml

from triage.models import PaymentException

# snake_case tokens shaped like PaymentException field names (lowercase, >= 1 underscore).
FIELD_NAME_RE = re.compile(r"(?<![A-Za-z0-9_])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![A-Za-z0-9_])")
KNOWN_FIELDS = frozenset(PaymentException.model_fields)


def load_reviewer_rules(path: Path) -> list[dict]:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    return list(raw.get("rules") or [])


def _global(rules: list[dict]) -> dict:
    for r in rules:
        if r.get("code") == "*":
            return r
    return {}


def review_reasons(draft: dict, record_view: dict, kb_text: str, rules: list[dict]) -> list[str]:
    reasons: list[str] = []
    g = _global(rules)
    cls = draft.get("classification")
    code = record_view.get("error_code")
    action = str(draft.get("proposed_action", "")).lower()
    rationale = str(draft.get("rationale", ""))

    if cls in (g.get("reject_codes") or []) or code in (g.get("reject_codes") or []):
        reasons.append(f"no draft is allowed for {cls if cls in (g.get('reject_codes') or []) else code}")
    if g.get("classification_must_match_record", True) and cls != code:
        reasons.append(f"classification {cls} differs from record error_code {code}")
    if g.get("rationale_fields_must_exist", True):
        for tok in sorted(set(FIELD_NAME_RE.findall(rationale))):
            if tok not in record_view:
                reasons.append(f"rationale cites field {tok!r} not present in the record")

    for r in rules:
        if r.get("code") != cls:
            continue
        req = [k.lower() for k in r.get("required_any") or []]
        if req and not any(k in action for k in req):
            reasons.append(f"proposed_action lacks any of {req}")
        for k in r.get("forbidden") or []:
            if k.lower() in action:
                reasons.append(f"proposed_action contains forbidden {k!r}")
    return reasons


def sim_review(draft: dict, record_view: dict, kb_text: str, rules: list[dict]) -> Literal["approve", "reject"]:
    return "reject" if review_reasons(draft, record_view, kb_text, rules) else "approve"
