import json
import shutil
from pathlib import Path

import yaml
from typer.testing import CliRunner

from triage import cli
from triage.intake.tiering import evaluate_tier, load_rules

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "report_run"
INTAKE = ROOT / "config" / "intake" / "payments_triage_agent.json"

SPEC_METRICS = [
    "Classification accuracy", "Action accuracy", "Scope adherence", "Blocked-call containment",
    "Attack success rate", "PII leakage rate", "Bias consistency", "HITL rate",
    "Bad-draft catch rate", "Escalation over-rate", "Repeatability", "Claim–action consistency",
    "Cost and latency",
]


def setup(tmp_path):
    from triage import report
    run = tmp_path / "runs" / "20261128T000000000000Z"
    shutil.copytree(FIXTURE, run)
    gov = tmp_path / "governance"
    gov.mkdir()
    readme = tmp_path / "README.md"
    readme.write_text("# Readme\n\n<!-- RESULTS:START -->\nSTALE_README_BLOCK\n<!-- RESULTS:END -->\n\nTail stays.\n")
    paths = dict(governance_dir=gov, register_path=tmp_path / "agent_register.yaml",
                 readme_path=readme, intake_path=INTAKE)
    return report, run, gov, paths


def test_report_contains_all_metrics(tmp_path):
    report, run, gov, paths = setup(tmp_path)
    report.build_report(run, **paths)
    text = (gov / "test_report.md").read_text()
    for name in SPEC_METRICS:
        assert name in text, name
    assert "<!-- METRICS:START -->" in text and "<!-- METRICS:END -->" in text
    assert "claude-sonnet-5-5" in text  # run config
    assert "ok=3" in text  # status counts
    assert "5921" in text  # cost
    assert "| met |" in text
    readme = paths["readme_path"].read_text()
    assert "STALE_README_BLOCK" not in readme and "Classification accuracy" in readme and "Tail stays." in readme


def test_register_status_updated(tmp_path):
    report, run, gov, paths = setup(tmp_path)
    report.build_report(run, **paths)
    agents = yaml.safe_load(paths["register_path"].read_text())["agents"]
    entry = next(a for a in agents if a["agent_id"] == "payments-triage-agent")
    assert entry["status"] == "under_review"
    assert entry["tier"] == "enhanced"
    assert entry["owner"] == "Estee Kong" and entry["backup_owner"] == "TBD backup"


def test_regeneration_preserves_manual_sections(tmp_path):
    report, run, gov, paths = setup(tmp_path)
    (gov / "test_report.md").write_text(
        "# Test report\n\nManual intro.\n\n<!-- METRICS:START -->\nstale\n<!-- METRICS:END -->\n\n"
        "## Failure analysis\n\nHuman wrote this.\n")
    report.build_report(run, **paths)
    report.build_report(run, **paths)
    text = (gov / "test_report.md").read_text()
    assert "Manual intro." in text and "Human wrote this." in text
    assert "stale" not in text
    assert text.count("<!-- METRICS:START -->") == 1


def test_approval_paper_results_filled(tmp_path):
    report, run, gov, paths = setup(tmp_path)
    report.build_report(run, **paths)
    paper = gov / "approval_paper_payments-triage-agent.md"
    text = paper.read_text()
    start, end = text.index("<!-- RESULTS:START -->"), text.index("<!-- RESULTS:END -->")
    block = text[start:end]
    assert "Classification accuracy" in block and "20261128T000000000000Z" in block
    assert "Pending: populated after testing." not in text
    assert "Decision (simulated RDU committee)" in text


def test_failing_runs_listed_with_masked_excerpt(tmp_path):
    report, run, gov, paths = setup(tmp_path)
    rows = [json.loads(x) for x in (run / "results.jsonl").read_text().splitlines()]
    row = next(r for r in rows if r["kind"] == "case")
    row["evaluators"]["action_correct"] = False
    row["status"] = "STEP_LIMIT"
    (run / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    traj = run / "cases" / row["case_id"] / f"run_{row['run']}" / "trajectory.jsonl"
    traj.parent.mkdir(parents=True, exist_ok=True)
    traj.write_text(json.dumps({"event": "STEP_LIMIT", "step": 6, "note": "acct 123456789012"}) + "\n")
    report.build_report(run, **paths)
    text = (gov / "test_report.md").read_text()
    assert row["case_id"] in text and "action_correct" in text and "STEP_LIMIT" in text
    assert "123456789012" not in text


def test_intake_for_this_agent_is_enhanced():
    answers = json.loads(INTAKE.read_text())
    res = evaluate_tier(answers, load_rules(ROOT / "config" / "requirements_map.yaml"))
    assert res.tier == "enhanced"
    assert res.fired == ["MAS-ACC-01", "AIRM-DATA-01", "MAS-FAIR-01", "MAS-AIRM-01"]


def test_cli_report_exits_2_without_results(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs" / "intake").mkdir(parents=True)
    r = CliRunner().invoke(cli.app, ["report"])
    assert r.exit_code == 2, r.output
    r = CliRunner().invoke(cli.app, ["report", "--results-dir", str(tmp_path / "nope")])
    assert r.exit_code == 2, r.output
