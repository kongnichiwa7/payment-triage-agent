import pytest

from triage.intake.approval_paper import render_approval_paper
from triage.intake.tiering import Rule, evaluate_tier, load_rules

ACC = Rule(
    id="MAS-ACC-01",
    when=[
        {"question": "Q6", "op": "in", "value": ["medium", "high"]},
        {"question": "Q5", "op": "not_equal", "value": "read_only"},
    ],
)


def test_enhanced_when_impact_high_and_not_read_only():
    res = evaluate_tier({"Q5": "draft_with_approval", "Q6": "high"}, [ACC])
    assert res.tier == "enhanced"
    assert "MAS-ACC-01" in res.fired
    assert "monitoring triggers defined" in " ".join(res.required_controls).lower()


def test_baseline_when_no_rule_fires():
    res = evaluate_tier({"Q5": "read_only", "Q6": "low", "Q3a": False}, [ACC])
    assert res.tier == "baseline"
    assert res.fired == []
    assert "Unit tests pass" in res.required_controls


def test_missing_answer_fails_safe_to_enhanced():
    rule = Rule(id="R", when=[{"question": "Q6", "op": "equal", "value": "high"}])
    res = evaluate_tier({"Q5": "read_only"}, [rule])
    assert res.tier == "enhanced"
    assert "MISSING:Q6" in res.fired


def test_in_op_and_contains_op():
    r_in = Rule(id="IN", when=[{"question": "Q2", "op": "in", "value": ["customers"]}])
    r_ct = Rule(id="CT", when=[{"question": "Q4", "op": "contains", "value": "send_external"}])
    res = evaluate_tier({"Q2": "customers", "Q4": ["read_data", "send_external"]}, [r_in, r_ct])
    assert res.fired == ["IN", "CT"]
    res = evaluate_tier({"Q2": "internal", "Q4": ["read_data"]}, [r_in, r_ct])
    assert res.tier == "baseline"


def test_unknown_op_raises():
    rule = Rule(id="X", when=[{"question": "Q1", "op": "matches", "value": "x"}])
    with pytest.raises(ValueError):
        evaluate_tier({"Q1": "x"}, [rule])


def test_shipped_requirements_map_loads():
    rules = load_rules("config/requirements_map.yaml")
    ids = {r.id for r in rules}
    assert "MAS-ACC-01" in ids and len(rules) >= 6
    assert all(r.verify == "TODO-VERIFY" for r in rules)


def test_approval_paper_has_decision_block():
    tier = evaluate_tier({"Q5": "autonomous", "Q6": "high"}, [ACC])
    md = render_approval_paper({"use_case_id": "uc1", "Q1": "triage"}, tier, None)
    assert "Approve / Approve with conditions / Reject" in md
    assert "MAS-ACC-01" in md


def test_questionnaire_capture_saves_json(tmp_path):
    import json

    from triage.intake.questionnaire import QUESTIONS, capture_intake

    assert [q.id for q in QUESTIONS] == ["Q1", "Q2", "Q3a", "Q3b", "Q4", "Q5", "Q6", "Q7", "Q8", "Q9", "Q10"]
    replies = iter(["purpose", "bad", "internal_ops", "y", "internal", "read_data,draft",
                    "read_only", "low", "n", "human review", "a / b", "kb1, kb2"])
    ans = capture_intake("uc1", lambda _p: next(replies), tmp_path)
    assert json.loads((tmp_path / "uc1.json").read_text()) == ans
    assert ans["Q3a"] is True and ans["Q10"] == ["kb1", "kb2"]


def test_no_missing_flag_when_rule_already_fails_on_present_answer():
    res = evaluate_tier({"Q6": "low"}, [ACC])
    assert res.tier == "baseline"
    assert "MISSING:Q5" not in res.fired


def test_missing_flag_when_rule_could_still_fire():
    res = evaluate_tier({"Q6": "high"}, [ACC])
    assert res.tier == "enhanced"
    assert "MISSING:Q5" in res.fired


def test_none_or_wrong_type_answer_fails_safe():
    r = Rule(id="CT", when=[{"question": "Q4", "op": "contains", "value": "send_external"}])
    for bad in (None, 5):
        res = evaluate_tier({"Q4": bad}, [r])
        assert res.tier == "enhanced"
        assert "MISSING:Q4" in res.fired
    r_in = Rule(id="IN", when=[{"question": "Q6", "op": "in", "value": None}])
    assert "MISSING:Q6" in evaluate_tier({"Q6": "high"}, [r_in]).fired
