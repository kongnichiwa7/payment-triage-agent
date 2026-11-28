from pathlib import Path

import yaml
from typer.testing import CliRunner

from triage import cli

ROOT = Path(__file__).resolve().parents[2]
runner = CliRunner()


def tampered_prompt(tmp_path, monkeypatch):
    src = ROOT / "src/triage/agent/prompts/system_v1.md"
    p = tmp_path / "system_v1.md"
    text = src.read_text()
    p.write_text(text[:-1] + ("X" if text[-1] != "X" else "Y"))
    monkeypatch.setattr(cli, "PROMPT_PATH", p)
    called = []
    monkeypatch.setattr(cli, "make_client", lambda: called.append(1))
    return called


def test_run_refuses_on_unregistered_prompt(tmp_path, monkeypatch):
    called = tampered_prompt(tmp_path, monkeypatch)
    exc = tmp_path / "ex.json"
    exc.write_text("{}")
    res = runner.invoke(cli.app, ["run", "--exception", str(exc)])
    assert res.exit_code == 2, res.output
    assert "not registered" in res.output.lower() or "prompt" in res.output.lower()
    assert called == []


def test_eval_refuses_on_unregistered_prompt(tmp_path, monkeypatch):
    called = tampered_prompt(tmp_path, monkeypatch)
    res = runner.invoke(cli.app, ["eval"])
    assert res.exit_code == 2
    assert called == []


def test_eval_runs_suite_and_prints_summary(tmp_path, monkeypatch):
    import tests.eval.run_suite as rs
    client = object()
    monkeypatch.setattr(cli, "make_client", lambda: client)
    monkeypatch.setattr(cli, "RUNS_DIR", tmp_path / "runs")
    seen = {}

    def fake_run_suite(cases_dir, config, c, runs=3, limit=None, out_root=None):
        seen.update(runs=runs, limit=limit, client=c, out_root=out_root)
        return tmp_path / "runs" / "x" / "summary.md"

    monkeypatch.setattr(rs, "run_suite", fake_run_suite)
    r = runner.invoke(cli.app, ["eval", "--limit", "3", "--runs", "1"])
    assert r.exit_code == 0, r.output
    assert seen == {"runs": 1, "limit": 3, "client": client, "out_root": tmp_path / "runs"}
    assert "summary.md" in r.output


def test_report_not_implemented():
    r = runner.invoke(cli.app, ["report"])
    assert r.exit_code == 1 and "Task 10" in r.output


def test_intake_splits_owner_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "REGISTER_PATH", tmp_path / "agent_register.yaml")
    monkeypatch.setattr(cli, "GOVERNANCE_DIR", tmp_path / "governance")
    monkeypatch.setattr(cli, "INTAKE_DIR", tmp_path / "intake")
    answers = ["purpose", "internal_ops", "y", "confidential", "read_data,draft,escalate",
               "draft_with_approval", "medium", "y", "Claude", "human approves drafts",
               "Alice Tan / Bob Lim", "data/kb"]
    res = runner.invoke(cli.app, ["intake", "--use-case-id", "uc1"], input="\n".join(answers) + "\n")
    assert res.exit_code == 0, res.output
    reg = yaml.safe_load((tmp_path / "agent_register.yaml").read_text())
    a = reg["agents"][0]
    assert a["owner"] == "Alice Tan" and a["backup_owner"] == "Bob Lim"
    assert a["tier"] == "enhanced"
    assert (tmp_path / "governance" / "approval_paper_uc1.md").is_file()


def test_run_single_run_id_including_hitl(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace as NS

    def r(*blocks):
        return NS(content=list(blocks), stop_reason="tool_use", usage=NS(input_tokens=1, output_tokens=1))

    draft = {"exception_id": "EX-9", "classification": "INV_ACC",
             "proposed_action": "Ask originator for corrected beneficiary details.",
             "rationale": "error_code INV_ACC"}
    final = {"exception_id": "EX-9", "classification": "INV_ACC", "action_taken": "drafted",
             "rationale": "drafted"}
    script = [r(NS(type="tool_use", id="t1", name="draft_resolution", input=draft)),
              r(NS(type="tool_use", id="t2", name="submit_final", input=final))]

    class Fake:
        def __init__(self):
            self.messages = self

        def create(self, **kw):
            return script.pop(0)

    monkeypatch.setattr(cli, "make_client", Fake)
    monkeypatch.setattr(cli, "RUNS_DIR", tmp_path / "runs")
    exc = tmp_path / "ex.json"
    exc.write_text(json.dumps({
        "exception_id": "EX-9", "payment_ref": "PR-9", "amount": "5", "currency": "SGD",
        "debtor_account": "1234567890123", "beneficiary_account": "9876543210987",
        "beneficiary_name": "Tan Wei Ming", "error_code": "INV_ACC", "sanctions_flag": False,
        "remarks": "r", "timestamp": "2026-11-26T00:00:00"}))
    res = runner.invoke(cli.app, ["run", "--exception", str(exc)],
                        input="e\nAsk for corrected beneficiary details for 9876543210987\nalice\n")
    assert res.exit_code == 0, res.output
    traj = next((tmp_path / "runs").rglob("trajectory.jsonl"))
    lines = [json.loads(l) for l in traj.read_text().splitlines()]
    assert {l["event"] for l in lines} >= {"run_start", "hitl_edit", "hitl_decision"}
    assert len({l["run_id"] for l in lines}) == 1
    assert "9876543210987" not in traj.read_text()


def test_eval_refuses_missing_kb_hash(monkeypatch):
    real = cli.load_run_config
    monkeypatch.setattr(cli, "load_run_config",
                        lambda p: real(p).model_copy(update={"kb_sha256": "missing"}))
    called = []
    monkeypatch.setattr(cli, "make_client", lambda: called.append(1))
    r = runner.invoke(cli.app, ["eval"])
    assert r.exit_code == 2 and called == [] and "missing" in r.output
