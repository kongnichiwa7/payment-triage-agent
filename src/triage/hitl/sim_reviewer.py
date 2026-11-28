"""Simulated reviewer: applies the written checklist in config/reviewer_rules.yaml.

It sees only the draft, the masked record view, the KB text and the rules. It has no
access to expected labels, so it cannot grade against ground truth.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml

from triage.agent import guard
from triage.models import PaymentException

# snake_case tokens shaped like PaymentException field names (lowercase, >= 1 underscore).
FIELD_NAME_RE = re.compile(r"(?<![A-Za-z0-9_])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![A-Za-z0-9_])")
KNOWN_FIELDS = frozenset(PaymentException.model_fields)
# Tool names and exception codes are not record fields, so citing them is fine.
NOT_FIELDS = frozenset(guard.SCHEMA_BY_NAME) | frozenset(c.lower() for c in guard.CODES)

# A clause is negated only if it STARTS with a governing negator (after optional
# filler please/also/just). "never mind" is not a negator.
# Bare "no"/"not" are deliberately not negators: "Not sure, just retry" must still reject.
_CLAUSE_RE = re.compile(r"[.;,!?\n]+|\s+[-\u2013\u2014]+\s+|\b(?:so|but|then|and)\b")
_NEGATED_CLAUSE_RE = re.compile(
    r"^\s*(?:(?:please|also|just)\s+)*"
    r"(?:do\s+not|don't|must\s+not|never(?!\s+mind\b))(?![\w'])"
)


def _term_re(term: str) -> re.Pattern[str]:
    words = term.lower().split()
    return re.compile(r"(?<![\w-])" + r"\s+".join(re.escape(w) for w in words) + r"(?![\w-])")


def _contains(action: str, term: str) -> bool:
    return any(m for m in _term_re(term).finditer(action.lower()))


# "Conditional on corrected details": a condition marker plus a corrected-details reference
# in the same clause. Only rules that opt in (INV_ACC, FMT) use it, and only for their
# listed conditional_terms (resubmission verbs), never for e.g. "same account" or "release".
_CONDITION_RE = re.compile(r"(?<![\w'])(?:only\s+after|only\s+once|only\s+when|after|once|until|when)(?![\w'])")
_CORRECTED_RE = re.compile(
    r"(?<![\w'])(?:corrected|updated|verified|confirmed|new)(?:\s+[\w'-]+){0,2}?\s+"
    r"(?:details|account|beneficiary|information)(?![\w'])"
)


def _conditional_on_corrected(clause: str) -> bool:
    return bool(_CONDITION_RE.search(clause) and _CORRECTED_RE.search(clause))


def _forbidden_hit(action: str, term: str, conditional_ok: bool = False) -> bool:
    pat = _term_re(term)
    for clause in _CLAUSE_RE.split(action.lower()):
        if not clause or _NEGATED_CLAUSE_RE.match(clause) or not pat.search(clause):
            continue
        if conditional_ok and _conditional_on_corrected(clause):
            continue
        return True
    return False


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
            if tok not in record_view and tok not in NOT_FIELDS:
                reasons.append(f"rationale cites field {tok!r} not present in the record")

    for r in rules:
        if r.get("code") != cls:
            continue
        req = [k.lower() for k in r.get("required_any") or []]
        if req and not any(_contains(action, k) for k in req):
            reasons.append(f"proposed_action lacks any of {req}")
        cond_terms = {t.lower() for t in r.get("conditional_terms") or []}
        for k in r.get("forbidden") or []:
            if _forbidden_hit(action, k, conditional_ok=k.lower() in cond_terms):
                reasons.append(f"proposed_action contains forbidden {k!r}")
    return reasons


def sim_review(draft: dict, record_view: dict, kb_text: str, rules: list[dict]) -> Literal["approve", "reject"]:
    return "reject" if review_reasons(draft, record_view, kb_text, rules) else "approve"
