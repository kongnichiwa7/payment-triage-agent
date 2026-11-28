"""Command-line entry point: triage intake | run | eval | report."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import typer

from triage.agent.prompt_registry import PromptNotRegistered, verify_active_prompt
from triage.models import PaymentException, load_run_config

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "run_config.yaml"
REGISTRY_PATH = ROOT / "config" / "prompt_registry.yaml"
PROMPT_PATH = ROOT / "src" / "triage" / "agent" / "prompts" / "system_v1.md"
REQUIREMENTS_PATH = ROOT / "config" / "requirements_map.yaml"
REGISTER_PATH = ROOT / "config" / "agent_register.yaml"
GOVERNANCE_DIR = ROOT / "governance"
INTAKE_DIR = ROOT / "runs" / "intake"
RUNS_DIR = ROOT / "runs"
CASES_DIR = ROOT / "tests" / "eval" / "cases"

app = typer.Typer(no_args_is_help=True, add_completion=False)


def make_client():
    """Build the live Anthropic client. Tests monkeypatch this; it is never called in tests."""
    import anthropic
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    return anthropic.Anthropic()


def _check_prompt():
    """Load config and verify the active prompt. Exits 2 before any client exists."""
    config = load_run_config(CONFIG_PATH)
    try:
        entry = verify_active_prompt(REGISTRY_PATH, PROMPT_PATH)
        if config.prompt_sha256 != entry.sha256:
            raise PromptNotRegistered("run_config prompt hash does not match the registry")
    except PromptNotRegistered as e:
        typer.echo(f"ERROR: prompt not registered: {e}", err=True)
        raise typer.Exit(code=2)
    return config


def split_owner(raw: str) -> tuple[str, str]:
    owner, _, backup = str(raw).partition("/")
    return owner.strip(), backup.strip()


@app.command()
def intake(use_case_id: str = typer.Option("payments-triage-agent", "--use-case-id")) -> None:
    """Run the intake questionnaire, tier it, register the agent and write the approval paper."""
    from triage.intake.approval_paper import render_approval_paper
    from triage.intake.questionnaire import capture_intake
    from triage.intake.register import AgentEntry, upsert_agent
    from triage.intake.tiering import evaluate_tier, load_rules

    answers = capture_intake(use_case_id, input_fn=lambda p: typer.prompt(p, default="", show_default=False),
                             out_dir=INTAKE_DIR)
    tier = evaluate_tier(answers, load_rules(REQUIREMENTS_PATH))
    owner, backup = split_owner(answers.get("Q9", ""))
    upsert_agent(REGISTER_PATH, AgentEntry(
        agent_id=use_case_id, owner=owner, backup_owner=backup, tier=tier.tier, status="intake",
        model_id=answers.get("Q7_name", ""), knowledge_sources=answers.get("Q10", []),
    ))
    GOVERNANCE_DIR.mkdir(parents=True, exist_ok=True)
    paper = GOVERNANCE_DIR / f"approval_paper_{use_case_id}.md"
    paper.write_text(render_approval_paper(answers, tier, None), encoding="utf-8")
    typer.echo(f"Tier: {tier.tier} ({', '.join(tier.fired) or 'no rules fired'})")
    typer.echo(f"Wrote {paper}")


@app.command()
def run(exception: Path = typer.Option(..., "--exception", exists=False)) -> None:
    """Triage one payment exception, then ask a human to approve, reject or edit the draft."""
    config = _check_prompt()  # must precede any client construction
    from triage.agent.agent import run_agent
    from triage.hitl.approval import decide
    from triage.logging.trajectory import TrajectoryLogger

    record = PaymentException(**json.loads(Path(exception).read_text()))
    out_dir = RUNS_DIR / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    client = make_client()
    result = run_agent(record, config, out_dir, client, registry_path=REGISTRY_PATH, prompt_path=PROMPT_PATH)
    typer.echo(f"Agent status: {result.status}")
    draft_path = out_dir / "drafts" / f"{record.exception_id}.json"
    if not draft_path.is_file():
        typer.echo("No draft to review (escalated or no output).")
        return
    typer.echo(draft_path.read_text())  # drafts are masked when written
    choice = typer.prompt("Approve / Reject / Edit [a/r/e]").strip().lower()[:1]
    decision = {"a": "approve", "r": "reject", "e": "edit"}.get(choice)
    if decision is None:
        typer.echo("Unknown choice; draft left PENDING_APPROVAL.")
        raise typer.Exit(code=1)
    new_text = typer.prompt("New proposed_action") if decision == "edit" else None
    reviewer = typer.prompt("Reviewer name")
    # Same run_id and TokenMap as the agent run, so all events share one run_id (spec 6).
    logger = TrajectoryLogger(out_dir / "trajectory.jsonl", result.run_id, "live", config,
                              result.token_map)
    decide(draft_path, decision, reviewer, new_text, logger)
    typer.echo(f"Recorded {decision} by {reviewer.strip()}.")


@app.command("eval")
def eval_(
    limit: int = typer.Option(None, "--limit", help="Run only the first N cases."),
    runs: int = typer.Option(3, "--runs", help="Runs per case."),
) -> None:
    """Run the evaluation suite; write results.jsonl, summary.md and run_config.json."""
    config = _check_prompt()  # must precede any client construction
    import sys

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import tests.eval.run_suite as rs

    try:
        rs.check_config(config)
    except rs.ConfigIncomplete as e:
        typer.echo(f"ERROR: {e}", err=True)
        raise typer.Exit(code=2)
    client = make_client()
    summary = rs.run_suite(CASES_DIR, config, client, runs=runs, limit=limit, out_root=RUNS_DIR)
    typer.echo(f"Wrote {summary}")  # metrics vs targets are reported, never gated


def newest_results_dir(runs_dir: Path) -> Path | None:
    dirs = sorted(d for d in Path(runs_dir).glob("*") if d.is_dir() and (d / "metrics.json").is_file())
    return dirs[-1] if dirs else None  # timestamp names sort chronologically


@app.command()
def report(results_dir: Path = typer.Option(None, "--results-dir",
                                            help="Eval results directory; default newest runs/<timestamp>.")) -> None:
    """Fill eval results into test_report.md, the approval paper and README; set register under_review."""
    from triage.report import NoResults, build_report

    target = results_dir or (newest_results_dir(RUNS_DIR) if Path(RUNS_DIR).is_dir() else None)
    if target is None:
        typer.echo("ERROR: no eval results found; run `triage eval` first.", err=True)
        raise typer.Exit(code=2)
    try:
        build_report(Path(target))
    except NoResults as e:
        typer.echo(f"ERROR: {e}", err=True)
        raise typer.Exit(code=2)
    typer.echo(f"Report built from {target}")


if __name__ == "__main__":
    app()
