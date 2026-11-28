"""Checks pinned to the human-verified config/requirements_map.yaml.

If the map is edited, these tests should fail until the change is
re-verified and the expectations below are updated to match.
"""
from pathlib import Path

import yaml

from triage.intake.tiering import evaluate_tier, load_rules

MAP = Path(__file__).resolve().parents[2] / "config" / "requirements_map.yaml"

EXPECTED_RESULTS = {
    "MAS-ACC-01": "enhanced",
    "AIRM-DATA-01": "enhanced",
    "MAS-FAIR-01": "enhanced",
    "MAS-TRN-01": "baseline",
    "MAS-AIRM-01": "enhanced",
    "IMDA-AGT-01": "enhanced",
    "IMDA-AGT-02": "enhanced",
    "IMDA-AGT-03": "enhanced",
}

# Answers for the payments triage agent itself (draft-with-approval, PII,
# third-party model, internal ops users).
TRIAGE_AGENT = {
    "Q2": "internal_ops", "Q3a": True, "Q4": ["read_data", "draft", "escalate"],
    "Q5": "draft_with_approval", "Q6": "high", "Q7": True,
}
LOW_RISK = {
    "Q2": "internal_ops", "Q3a": False, "Q4": ["read_data"],
    "Q5": "read_only", "Q6": "low", "Q7": False,
}


def _raw():
    return yaml.safe_load(MAP.read_text())


def _rules():
    return load_rules(MAP)


def test_ids_and_results_match_verified_map():
    assert {r.id: r.result for r in _rules()} == EXPECTED_RESULTS


def test_old_ethics_id_is_gone():
    assert "MAS-ETH-01" not in {r.id for r in _rules()}


def test_linked_questions_match_conditions():
    for r in _rules():
        assert set(r.linked_questions) == {c["question"] for c in r.when}, r.id


def test_all_entries_verified():
    for e in _raw():
        assert "TODO-VERIFY" not in str(e.get("source_ref")), e["id"]
        assert e.get("source_ref"), e["id"]
        assert e.get("verified_by"), e["id"]
        assert e.get("verified_date"), e["id"]


def test_triage_agent_is_enhanced_with_expected_rules():
    res = evaluate_tier(TRIAGE_AGENT, _rules())
    assert res.tier == "enhanced"
    assert res.fired == ["MAS-ACC-01", "AIRM-DATA-01", "MAS-FAIR-01", "MAS-AIRM-01"]


def test_low_risk_use_case_is_baseline():
    res = evaluate_tier(LOW_RISK, _rules())
    assert res.tier == "baseline"
    assert res.fired == []


def test_fairness_fires_on_impact_alone():
    res = evaluate_tier({**LOW_RISK, "Q6": "medium"}, _rules())
    assert res.tier == "enhanced"
    assert res.fired == ["MAS-FAIR-01"]


def test_transparency_is_informational_only():
    res = evaluate_tier({**LOW_RISK, "Q2": "customers"}, _rules())
    assert res.tier == "baseline"
    assert "MAS-TRN-01" not in res.fired


def test_write_and_send_actions_force_enhanced():
    for action, rule_id in (("write_to_system", "IMDA-AGT-02"), ("send_external", "IMDA-AGT-03")):
        res = evaluate_tier({**LOW_RISK, "Q4": ["read_data", action]}, _rules())
        assert res.tier == "enhanced" and res.fired == [rule_id]


def test_autonomous_forces_enhanced():
    res = evaluate_tier({**LOW_RISK, "Q5": "autonomous"}, _rules())
    assert res.fired == ["IMDA-AGT-01"]
