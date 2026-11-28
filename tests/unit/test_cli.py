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


def test_eval_and_report_not_implemented():
    r = runner.invoke(cli.app, ["eval"])
    assert r.exit_code == 1 and "Task 9" in r.output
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
