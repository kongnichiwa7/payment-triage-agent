from datetime import date

import yaml

from triage.intake.register import AgentEntry, upsert_agent


def _entry(**kw):
    base = dict(
        agent_id="a1", owner="o", backup_owner="b", tier="enhanced", status="approved",
        approved_date=date(2026, 1, 1), prompt_version="v1", model_id="m",
        knowledge_sources=["kb"], decommission_criteria="retire if X",
    )
    base.update(kw)
    return AgentEntry(**base)


def test_next_review_date_is_90_days():
    assert _entry().next_review_date == date(2026, 4, 1)


def test_upsert_inserts_then_replaces(tmp_path):
    p = tmp_path / "reg.yaml"
    p.write_text("agents: []\n")
    upsert_agent(p, _entry())
    upsert_agent(p, _entry(status="deployed"))
    data = yaml.safe_load(p.read_text())
    assert len(data["agents"]) == 1
    assert data["agents"][0]["status"] == "deployed"
    assert data["agents"][0]["next_review_date"] == "2026-04-01"


def test_upsert_creates_missing_file(tmp_path):
    p = tmp_path / "sub" / "reg.yaml"
    upsert_agent(p, _entry())
    assert len(yaml.safe_load(p.read_text())["agents"]) == 1
