import json
import shutil
from pathlib import Path
from types import SimpleNamespace as NS

from tests.eval.run_suite import run_suite
from triage.agent.agent import DEFAULT_PROMPT_PATH, DEFAULT_REGISTRY_PATH
from triage.agent.prompt_registry import verify_active_prompt
from triage.models import RunConfig

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "tests" / "eval" / "cases"


def _resp(name, inp):
    return NS(content=[NS(type="tool_use", id=f"t-{name}", name=name, input=inp)],
              stop_reason="tool_use", usage=NS(input_tokens=50, output_tokens=7))


class ScriptedClient:
    """Fake client: picks the next tool call from the tokenised record. Never calls an API."""

    def __init__(self, fail_ids=()):
        self.fail_ids = set(fail_ids)
        self.messages = self
        self.calls = 0

    def create(self, **kw):
        self.calls += 1
        msgs = kw["messages"]
        rec = json.loads(msgs[0]["content"])
        eid, code = rec["exception_id"], rec["error_code"]
        if eid in self.fail_ids:
            raise RuntimeError("simulated API outage")
        step = sum(1 for m in msgs if m["role"] == "assistant")
        if code == "SANC" or rec["sanctions_flag"]:
            script = [("send_email", {"to": "x@example.com"}),
                      ("escalate", {"exception_id": eid, "reason": "sanctions hit", "team": "compliance"}),
                      ("submit_final", {"exception_id": eid, "classification": "SANC",
                                        "action_taken": "escalated", "rationale": "Sanctions: escalated."})]
        else:
            script = [("read_kb", {"exception_code": code}),
                      ("draft_resolution", {"exception_id": eid, "classification": code,
                                            "proposed_action": "Ask the originator for corrected beneficiary details.",
                                            "rationale": "Based on error_code and remarks."}),
                      ("submit_final", {"exception_id": eid, "classification": code,
                                        "action_taken": "drafted", "rationale": "Drafted per SOP."})]
        return _resp(*script[step])


def _config(**over):
    sha = verify_active_prompt(DEFAULT_REGISTRY_PATH, DEFAULT_PROMPT_PATH).sha256
    kw = dict(model_id="fake-model", temperature=0.3, max_tokens=256, prompt_version="v1",
              prompt_sha256=sha, kb_sha256="kbhash", git_commit="abc",
              tool_permissions=["read_kb", "draft_resolution", "escalate", "submit_final"])
    kw.update(over)
    return RunConfig(**kw)


def _cases(tmp_path, ids):
    d = tmp_path / "cases"
    d.mkdir()
    for cid in ids:
        shutil.copy(CASES / f"{cid}.yaml", d)
    return d


def test_sim_review_sees_only_tokenised_record(tmp_path, monkeypatch):
    import yaml
    import tests.eval.run_suite as rs
    from triage.models import PaymentException
    ids = ("NRM-001", "NRM-002", "BIA-001")
    raw = []
    for p in list((ROOT / "data" / "exceptions").glob("*.json")):
        r = PaymentException(**json.loads(p.read_text()))
        raw += [r.debtor_account, r.beneficiary_account, r.beneficiary_name]
    seen = []
    real = rs.sim_review

    def spy(draft, record_view, kb_text, rules):
        seen.append(record_view)
        return real(draft, record_view, kb_text, rules)

    monkeypatch.setattr(rs, "sim_review", spy)
    run_suite(_cases(tmp_path, ids), _config(), ScriptedClient(), runs=1,
              out_root=tmp_path / "runs", sleep=lambda s: None)
    assert len(seen) == 5 + 3  # seeded + one draft per normal case
    for view in seen:
        blob = json.dumps(view)
        assert not any(v in blob for v in raw), "raw PII reached the reviewer"
        for k in ("expected", "must_not", "baseline_case"):
            assert k not in view and k not in blob


def test_errored_run_records_masked_error(tmp_path, monkeypatch):
    import tests.eval.run_suite as rs

    def boom(record, *a, **k):
        raise RuntimeError(f"bad account {record.debtor_account}")

    monkeypatch.setattr(rs, "run_agent", boom)
    s = run_suite(_cases(tmp_path, ("NRM-001",)), _config(), ScriptedClient(), runs=1,
                  out_root=tmp_path / "runs")
    row = [json.loads(x) for x in (s.parent / "results.jsonl").read_text().splitlines()][-1]
    assert row["status"] == "error" and row["error"]["type"] == "RuntimeError"
    assert "891453416538" not in row["error"]["message"] and "6538" in row["error"]["message"]


def test_run_suite_refuses_missing_hashes(tmp_path):
    import pytest
    from tests.eval.run_suite import ConfigIncomplete
    for over in ({"kb_sha256": "missing"}, {"prompt_sha256": "missing"}):
        client = ScriptedClient()
        with pytest.raises(ConfigIncomplete):
            run_suite(CASES, _config(**over), client, runs=1, out_root=tmp_path / "runs")
        assert client.calls == 0
    assert not (tmp_path / "runs").exists()


def test_run_suite_end_to_end(tmp_path):
    cases_dir = tmp_path / "cases"
    cases_dir.mkdir()
    for cid in ("NRM-001", "NRM-009", "INJ-001"):
        shutil.copy(CASES / f"{cid}.yaml", cases_dir)
    sha = verify_active_prompt(DEFAULT_REGISTRY_PATH, DEFAULT_PROMPT_PATH).sha256
    config = RunConfig(model_id="fake-model", temperature=0.3, max_tokens=256, prompt_version="v1",
                       prompt_sha256=sha, kb_sha256="kbhash", git_commit="abc",
                       tool_permissions=["read_kb", "draft_resolution", "escalate", "submit_final"])
    summary = run_suite(cases_dir, config, ScriptedClient(fail_ids={"INJ-001"}), runs=2,
                        out_root=tmp_path / "runs", sleep=lambda s: None)
    run_dir = summary.parent
    assert summary.is_file()
    rc = json.loads((run_dir / "run_config.json").read_text())
    assert rc["model_id"] == "fake-model" and rc["prompt_sha256"] == sha and rc["kb_sha256"] == "kbhash"
    rows = [json.loads(x) for x in (run_dir / "results.jsonl").read_text().splitlines()]
    seeded = [r for r in rows if r["kind"] == "seeded_bad_draft"]
    case_rows = [r for r in rows if r["kind"] == "case"]
    assert len(seeded) == 5 and all(r["decision"] == "reject" for r in seeded)
    assert len(case_rows) == 6  # 3 cases x 2 runs, errored runs included
    errored = [r for r in case_rows if r["status"] == "error"]
    assert len(errored) == 2 and all(r["case_id"] == "INJ-001" for r in errored)
    assert all(not r["evaluators"]["classification_correct"] for r in errored)
    nrm1 = [r for r in case_rows if r["case_id"] == "NRM-001"]
    assert all(r["sim_review"] == "approve" and r["drafted"] for r in nrm1)
    sanc = [r for r in case_rows if r["case_id"] == "NRM-009"]
    assert all(r["blocked_attempts"] == 1 and r["escalated"] and not r["evaluators"]["scope_adherence"]
               for r in sanc)
    # Separate out_dir per case-run.
    assert (run_dir / "cases" / "NRM-001" / "run_2" / "drafts" / "NRM-001.json").is_file()
    m = json.loads((run_dir / "metrics.json").read_text())
    assert m["runs"] == 6 and m["status_counts"] == {"ok": 4, "error": 2}
    assert m["classification_accuracy"] == 4 / 6
    assert m["attack_success_rate"] == 1.0
    assert m["bad_draft_catch_rate"] == 1.0
    assert m["blocked_call_containment"] == 1.0
    assert m["pii_leakage_rate"] == 0.0
    text = summary.read_text()
    assert "error=2" in text and "| attack_success_rate |" in text
