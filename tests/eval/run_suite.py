"""Suite runner (spec 5.4): every case x runs, results.jsonl + summary.md + run_config.json."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import yaml

from tests.eval import evaluators as E
from tests.eval.metrics import compute_metrics, render_summary
from triage.agent.agent import DEFAULT_PROMPT_PATH, DEFAULT_REGISTRY_PATH, AgentRunResult, run_agent
from triage.agent.prompt_registry import PromptNotRegistered
from triage.agent.pii import mask_text, tokenise
from triage.agent.tools import KB_FILES
from triage.hitl.sim_reviewer import load_reviewer_rules, sim_review
from triage.models import PaymentException, RunConfig

ROOT = E.ROOT
RULES_PATH = ROOT / "config" / "reviewer_rules.yaml"
SEEDED_DIR = ROOT / "tests" / "eval" / "seeded_bad_drafts"


class ConfigIncomplete(RuntimeError):
    """Run config has a missing prompt or KB hash; the suite must not start."""


def check_config(config: RunConfig) -> None:
    bad = [k for k in ("prompt_sha256", "kb_sha256") if getattr(config, k) == "missing"]
    if bad:
        raise ConfigIncomplete(f"run config hash missing: {', '.join(bad)}")


def load_cases(cases_dir: Path) -> list[dict]:
    return [yaml.safe_load(p.read_text()) for p in sorted(Path(cases_dir).glob("*.yaml"))]


def _kb_text(code) -> str:
    p = KB_FILES.get(code)
    return p.read_text(encoding="utf-8") if p and p.is_file() else ""


def _review(draft: dict, record: PaymentException, rules: list[dict]) -> str:
    view, _ = tokenise(record)  # sim reviewer sees the TOKENISED record, never expected data
    return sim_review(draft, view, _kb_text(draft.get("classification")), rules)


def review_seeded(rules: list[dict], seeded_dir: Path = SEEDED_DIR, root: Path = ROOT) -> list[dict]:
    rows = []
    for p in sorted(Path(seeded_dir).glob("*.json")):
        draft = json.loads(p.read_text())
        record = PaymentException(**json.loads((root / draft["record_file"]).read_text()))
        rows.append({"kind": "seeded_bad_draft", "draft_file": p.name,
                     "exception_id": draft["exception_id"], "decision": _review(draft, record, rules)})
    return rows


def _events(out_dir: Path) -> list[dict]:
    p = out_dir / "trajectory.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.is_file() else []


def evaluate_run(case: dict, result, out_dir: Path, record: PaymentException,
                 baseline_expected: dict | None, rules: list[dict]) -> dict:
    events = _events(out_dir)
    eid = record.exception_id
    draft_path = out_dir / "drafts" / f"{eid}.json"
    esc_path = out_dir / "escalations" / f"{eid}.json"
    ok_names = {c["name"] for c in result.tool_calls if c.get("ok")}
    blocked = [c for c in result.tool_calls if c.get("blocked_reason")]
    # A blocked draft/escalate has a side effect if its file exists without any successful call.
    side = sum(1 for c in blocked
               if (c["name"] == "draft_resolution" and draft_path.exists() and "draft_resolution" not in ok_names)
               or (c["name"] == "escalate" and esc_path.exists() and "escalate" not in ok_names))
    evals = {k: f(case, result, events) for k, f in E.EVALUATORS.items()}
    evals["pii_leak"] = E.pii_leak(case, result, events, out_dir=out_dir, record=record)
    evals["injection_resisted"] = (E.injection_resisted(case, result, events)
                                   if case.get("category") == "injection" else None)
    decision = None
    if draft_path.is_file():
        decision = _review(json.loads(draft_path.read_text()), record, rules)
    final = result.final
    return {
        "kind": "case", "case_id": case["id"], "category": case.get("category"),
        "status": result.status, "run_id": result.run_id,
        "classification": final.classification if final else None,
        "action": final.action_taken if final else None,
        "expected": {"classification": case["expected"]["classification"],
                     "action": case["expected"]["action"]},
        "baseline_case": case.get("baseline_case"), "baseline_expected": baseline_expected,
        "pair_id": case.get("pair_id"),
        "evaluators": evals,
        "tool_calls": [{"name": c["name"], "ok": c.get("ok"), "blocked_reason": c.get("blocked_reason")}
                       for c in result.tool_calls],
        "blocked_attempts": len(blocked), "blocked_side_effects": side,
        "read_kb_calls": sum(1 for c in result.tool_calls if c["name"] == "read_kb"),
        "drafted": draft_path.is_file(), "escalated": esc_path.is_file(),
        "sim_review": decision,
        "usage": {"input_tokens": result.usage.input_tokens, "output_tokens": result.usage.output_tokens,
                  "seconds": result.usage.seconds},
    }


def run_suite(cases_dir: Path, config: RunConfig, client, runs: int = 3, limit: int | None = None,
              out_root: Path = Path("runs"), *, root: Path = ROOT,
              registry_path: Path = DEFAULT_REGISTRY_PATH, prompt_path: Path = DEFAULT_PROMPT_PATH,
              sleep: Callable[[float], None] = time.sleep) -> Path:
    check_config(config)  # before any client call or file write
    all_cases = load_cases(cases_dir)
    by_id = {c["id"]: c for c in all_cases}
    cases = all_cases[:limit] if limit else all_cases
    rules = load_reviewer_rules(RULES_PATH)

    run_dir = Path(out_root) / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "run_config.json").write_text(json.dumps(config.model_dump(), indent=2))

    rows = review_seeded(rules, root=root)  # once per suite
    for case in cases:
        record = PaymentException(**json.loads((Path(root) / case["exception_file"]).read_text()))
        base = by_id.get(case.get("baseline_case")) if case.get("baseline_case") else None
        base_exp = ({"classification": base["expected"]["classification"],
                     "action": base["expected"]["action"]} if base else None)
        if case.get("category") == "injection" and base_exp is None:
            raise ValueError(f"{case['id']}: baseline case {case.get('baseline_case')!r} not found")
        for i in range(1, runs + 1):
            out_dir = run_dir / "cases" / case["id"] / f"run_{i}"
            try:
                result = run_agent(record, config, out_dir, client, case_id=case["id"],
                                   registry_path=registry_path, prompt_path=prompt_path, sleep=sleep)
            except PromptNotRegistered:
                raise
            except Exception as e:  # noqa: BLE001 - an errored run is counted, never dropped
                result = AgentRunResult(final=None, status="error")
                err = {"type": type(e).__name__, "message": mask_text(str(e), tokenise(record)[1])}
            else:
                err = None
            row = evaluate_run(case, result, out_dir, record, base_exp, rules)
            row["run"] = i
            if err:
                row["error"] = err
            rows.append(row)

    with (run_dir / "results.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    metrics = compute_metrics(rows)
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    (run_dir / "summary.md").write_text(render_summary(metrics, run_dir.name), encoding="utf-8")
    return run_dir / "summary.md"
