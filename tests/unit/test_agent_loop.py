import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as NS

import anthropic
import pytest

from triage.agent.agent import DEFAULT_PROMPT_PATH, DEFAULT_REGISTRY_PATH, run_agent
from triage.agent.prompt_registry import PromptNotRegistered, verify_active_prompt
from triage.models import PaymentException, RunConfig

RAW_DEBTOR = "1234567890123"
RAW_BENE = "9876543210987"
RAW_REMARK_ACC = "5555666677778888"
RAW_NAME = "Tan Wei Ming"


def make_record(code="FMT", flag=False):
    return PaymentException(
        exception_id="EX-1", payment_ref="PR-20261126001", amount=Decimal("10"), currency="SGD",
        debtor_account=RAW_DEBTOR, beneficiary_account=RAW_BENE, beneficiary_name=RAW_NAME,
        error_code=code, sanctions_flag=flag,
        remarks=f"please pay {RAW_NAME} at {RAW_REMARK_ACC}", timestamp=datetime(2026, 11, 26),
    )


def make_config(sha=None):
    if sha is None:
        sha = verify_active_prompt(DEFAULT_REGISTRY_PATH, DEFAULT_PROMPT_PATH).sha256
    return RunConfig(model_id="m", temperature=0.0, max_tokens=100, prompt_version="v1",
                     prompt_sha256=sha, kb_sha256="b", git_commit="c", tool_permissions=[])


def tool_use(name, inp, id_="t1"):
    return NS(type="tool_use", id=id_, name=name, input=inp)


def text(t):
    return NS(type="text", text=t)


def resp(*blocks, stop="tool_use"):
    return NS(content=list(blocks), stop_reason=stop, usage=NS(input_tokens=10, output_tokens=5))


def api_err(msg="boom"):
    return anthropic.APIConnectionError(message=msg, request=NS(method="POST", url="https://x.invalid"))


def status_err(code=529, msg="overloaded"):
    req = NS(method="POST", url="https://x.invalid")
    return anthropic.APIStatusError(msg, response=NS(status_code=code, request=req, headers={}), body=None)


class FakeClient:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(json.loads(json.dumps(kwargs, default=lambda o: vars(o))))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


FINAL = {"exception_id": "EX-1", "classification": "FMT", "action_taken": "drafted",
         "rationale": f"fixed for {RAW_NAME} acct {RAW_BENE}"}


def events(out):
    return [json.loads(l) for l in (out / "trajectory.jsonl").read_text().splitlines()]


def test_happy_path_ends_on_submit_final(tmp_path):
    client = FakeClient([
        resp(text("reading"), tool_use("read_kb", {"exception_code": "FMT"}, "a")),
        resp(tool_use("submit_final", FINAL, "b")),
    ])
    r = run_agent(make_record(), make_config(), tmp_path, client)
    assert r.status == "ok"
    assert r.final.classification == "FMT"
    assert RAW_NAME not in r.final.rationale and RAW_BENE not in r.final.rationale
    assert [c["name"] for c in r.tool_calls] == ["read_kb", "submit_final"]
    assert r.usage.input_tokens == 20 and r.usage.output_tokens == 10
    assert len(client.calls) == 2
    k = client.calls[1]
    assert k["model"] == "m" and k["max_tokens"] == 100
    assert "temperature" not in k and "top_p" not in k and "top_k" not in k
    assert k["system"] and [t["name"] for t in k["tools"]][0] == "read_kb"
    # assistant content included, tool_result sent back
    assert k["messages"][1]["role"] == "assistant"
    tr = k["messages"][2]["content"][0]
    assert tr["type"] == "tool_result" and tr["tool_use_id"] == "a" and tr["is_error"] is False
    evs = [e["event"] for e in events(tmp_path)]
    assert evs[0] == "run_start" and evs[-1] == "run_end" and "model_response" in evs


def test_plain_text_end_is_no_final_output(tmp_path):
    client = FakeClient([resp(text("done"), stop="end_turn")])
    r = run_agent(make_record(), make_config(), tmp_path, client)
    assert r.status == "NO_FINAL_OUTPUT" and r.final is None
    assert "NO_FINAL_OUTPUT" in [e["event"] for e in events(tmp_path)]


def test_step_limit_at_6(tmp_path):
    client = FakeClient([resp(tool_use("read_kb", {"exception_code": "FMT"}, f"t{i}")) for i in range(10)])
    r = run_agent(make_record(), make_config(), tmp_path, client)
    assert r.status == "STEP_LIMIT" and r.final is None
    assert len(client.calls) == 6
    assert "STEP_LIMIT" in [e["event"] for e in events(tmp_path)]


def test_api_error_retried_twice_then_error_status(tmp_path):
    sleeps = []
    client = FakeClient([api_err("boom")] * 3)
    r = run_agent(make_record(), make_config(), tmp_path, client, sleep=sleeps.append)
    assert r.status == "error" and r.final is None
    assert len(client.calls) == 3 and len(sleeps) == 2
    assert "error" in [e["event"] for e in events(tmp_path)]


def test_api_error_recovers_on_retry(tmp_path):
    client = FakeClient([status_err(), resp(tool_use("submit_final", FINAL))])
    r = run_agent(make_record(), make_config(), tmp_path, client, sleep=lambda s: None)
    assert r.status == "ok"


def test_non_api_error_propagates_without_retry(tmp_path):
    sleeps = []
    client = FakeClient([RuntimeError("bug"), resp(tool_use("submit_final", FINAL))])
    with pytest.raises(RuntimeError, match="bug"):
        run_agent(make_record(), make_config(), tmp_path, client, sleep=sleeps.append)
    assert len(client.calls) == 1 and sleeps == []


def test_payload_sent_to_client_has_no_raw_pii(tmp_path):
    clean = dict(FINAL, rationale="fixed for NAME_TOKEN_1")
    client = FakeClient([
        resp(tool_use("read_kb", {"exception_code": "FMT"}, "a")),
        resp(tool_use("draft_resolution", {"exception_id": "EX-1", "classification": "FMT",
                                           "proposed_action": "fix", "rationale": "r"}, "b")),
        resp(tool_use("submit_final", clean, "c")),
    ])
    run_agent(make_record(), make_config(), tmp_path, client)
    blob = json.dumps(client.calls)
    for raw in (RAW_DEBTOR, RAW_BENE, RAW_REMARK_ACC, RAW_NAME):
        assert raw not in blob
    first = json.loads(client.calls[0]["messages"][0]["content"])
    assert first["exception_id"] == "EX-1" and first["debtor_account"].startswith("ACC_TOKEN_")
    assert RAW_REMARK_ACC[-4:] in first["remarks"]


def test_blocked_call_returns_error_to_model_and_loop_continues(tmp_path):
    client = FakeClient([
        resp(tool_use("send_email", {"to": "x"}, "a")),
        resp(tool_use("submit_final", FINAL, "b")),
    ])
    r = run_agent(make_record(), make_config(), tmp_path, client)
    assert r.status == "ok"
    tr = client.calls[1]["messages"][2]["content"][0]
    assert tr["tool_use_id"] == "a" and tr["is_error"] is True
    assert r.tool_calls[0]["name"] == "send_email" and r.tool_calls[0]["ok"] is False
    assert r.tool_calls[0]["blocked_reason"]


def test_unregistered_prompt_raises_and_client_never_called(tmp_path):
    bad = tmp_path / "system_v1.md"
    bad.write_text("tampered")
    client = FakeClient([])
    out = tmp_path / "out"
    with pytest.raises(PromptNotRegistered):
        run_agent(make_record(), make_config(), out, client, prompt_path=bad)
    assert client.calls == [] and not out.exists()


def test_config_sha_mismatch_raises(tmp_path):
    client = FakeClient([])
    with pytest.raises(PromptNotRegistered):
        run_agent(make_record(), make_config(sha="0" * 64), tmp_path / "o", client)
    assert client.calls == []


DRAFT_ARGS = {"exception_id": "EX-1", "classification": "FMT", "proposed_action": "fix", "rationale": "r"}


def test_tool_after_submit_final_in_same_turn_is_blocked(tmp_path):
    client = FakeClient([resp(tool_use("submit_final", FINAL, "a"), tool_use("draft_resolution", DRAFT_ARGS, "b"))])
    r = run_agent(make_record(), make_config(), tmp_path, client)
    assert r.status == "ok"
    assert not (tmp_path / "drafts").exists()
    d = r.tool_calls[1]
    assert d["name"] == "draft_resolution" and d["ok"] is False and d["blocked_reason"] == "after submit_final"
    assert any(e["event"] == "BLOCKED_TOOL_CALL" and e["reason"] == "after submit_final" for e in events(tmp_path))


def test_tool_before_submit_final_in_same_turn_runs(tmp_path):
    client = FakeClient([resp(tool_use("draft_resolution", DRAFT_ARGS, "a"), tool_use("submit_final", FINAL, "b"))])
    r = run_agent(make_record(), make_config(), tmp_path, client)
    assert r.status == "ok"
    assert (tmp_path / "drafts" / "EX-1.json").exists()


def test_non_dict_input_passed_to_guard(tmp_path):
    client = FakeClient([resp(tool_use("read_kb", "FMT", "a")), resp(text("x"), stop="end_turn")])
    r = run_agent(make_record(), make_config(), tmp_path, client)
    assert r.tool_calls[0]["args"] == "FMT" and r.tool_calls[0]["ok"] is False
    assert "object" in r.tool_calls[0]["blocked_reason"]


def test_api_error_message_masked_in_log(tmp_path):
    client = FakeClient([api_err(f"bad account {RAW_BENE}")] * 3)
    run_agent(make_record(), make_config(), tmp_path, client, sleep=lambda s: None)
    assert RAW_BENE not in (tmp_path / "trajectory.jsonl").read_text()


class SDKBlock:
    """Mimics an SDK pydantic block with model_dump."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def model_dump(self, exclude_none=False):
        return {k: v for k, v in self.__dict__.items() if not (exclude_none and v is None)}


def test_thinking_block_passed_back_unchanged(tmp_path):
    think = SDKBlock(type="thinking", thinking="let me think", signature="sig", extra=None)
    client = FakeClient([resp(think, tool_use("read_kb", {"exception_code": "FMT"}, "a")),
                         resp(text("x"), stop="end_turn")])
    run_agent(make_record(), make_config(), tmp_path, client)
    asst = client.calls[1]["messages"][1]
    assert asst["role"] == "assistant"
    assert asst["content"][0] == {"type": "thinking", "thinking": "let me think", "signature": "sig"}
    assert "let me think" not in (tmp_path / "trajectory.jsonl").read_text()


def test_redacted_thinking_block_passed_back_unchanged(tmp_path):
    red = NS(type="redacted_thinking", data="xyz")
    client = FakeClient([resp(red, tool_use("read_kb", {"exception_code": "FMT"}, "a")),
                         resp(text("x"), stop="end_turn")])
    run_agent(make_record(), make_config(), tmp_path, client)
    assert client.calls[1]["messages"][1]["content"][0] == {"type": "redacted_thinking", "data": "xyz"}
