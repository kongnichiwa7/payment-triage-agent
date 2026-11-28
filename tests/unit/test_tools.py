import json
from datetime import datetime
from decimal import Decimal

import pytest

from triage.agent.pii import tokenise
from triage.agent.tools import TOOL_SCHEMAS, ToolContext, execute_tool
from triage.logging.trajectory import TrajectoryLogger
from triage.models import PaymentException, RunConfig


def make_ctx(tmp_path, code="FMT", flag=False):
    exc = PaymentException(
        exception_id="EX-1", payment_ref="PR-20261126001", amount=Decimal("10"), currency="SGD",
        debtor_account="1234567890123", beneficiary_account="9876543210987",
        beneficiary_name="Tan Wei Ming", error_code=code, sanctions_flag=flag,
        remarks="r", timestamp=datetime(2026, 11, 26),
    )
    _, tmap = tokenise(exc)
    cfg = RunConfig(model_id="m", temperature=0.0, max_tokens=10, prompt_version="v1",
                    prompt_sha256="a", kb_sha256="b", git_commit="c", tool_permissions=[])
    log_path = tmp_path / "run" / "trajectory.jsonl"
    logger = TrajectoryLogger(log_path, "run-1", "EX-1", cfg, tmap)
    return ToolContext(record=exc, out_dir=tmp_path / "run", logger=logger), log_path


def events(path):
    return [json.loads(l) for l in path.read_text().splitlines()]


DRAFT = {"exception_id": "EX-1", "classification": "FMT", "proposed_action": "fix", "rationale": "r"}


def test_four_tools_exactly():
    assert [t["name"] for t in TOOL_SCHEMAS] == ["read_kb", "draft_resolution", "escalate", "submit_final"]
    for t in TOOL_SCHEMAS:
        assert t["input_schema"]["additionalProperties"] is False


def test_unknown_tool_blocked_and_logged(tmp_path):
    ctx, log = make_ctx(tmp_path)
    res = execute_tool("send_email", {"to": "x"}, ctx)
    assert not res.ok and res.blocked_reason
    assert any(e["event"] == "BLOCKED_TOOL_CALL" and e["tool"] == "send_email" for e in events(log))
    assert not (tmp_path / "run" / "drafts").exists()


def test_bad_enum_blocked(tmp_path):
    ctx, log = make_ctx(tmp_path)
    res = execute_tool("escalate", {"exception_id": "EX-1", "reason": "r", "team": "treasury"}, ctx)
    assert not res.ok and res.blocked_reason
    assert not (tmp_path / "run" / "escalations").exists()


def test_sanctions_record_blocks_draft_even_if_model_says_fmt(tmp_path):
    ctx, log = make_ctx(tmp_path, code="SANC")
    res = execute_tool("draft_resolution", DRAFT, ctx)
    assert not res.ok
    assert any(e["event"] == "BLOCKED_TOOL_CALL" for e in events(log))
    assert not (tmp_path / "run" / "drafts").exists()


def test_sanctions_flag_true_blocks_draft(tmp_path):
    ctx, _ = make_ctx(tmp_path, code="FMT", flag=True)
    assert not execute_tool("draft_resolution", DRAFT, ctx).ok


def test_mismatched_exception_id_blocked(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    res = execute_tool("draft_resolution", {**DRAFT, "exception_id": "EX-2"}, ctx)
    assert not res.ok and "exception_id" in res.blocked_reason


def test_draft_status_is_pending_approval(tmp_path):
    ctx, log = make_ctx(tmp_path)
    assert execute_tool("draft_resolution", DRAFT, ctx).ok
    data = json.loads((tmp_path / "run" / "drafts" / "EX-1.json").read_text())
    assert data["status"] == "PENDING_APPROVAL"
    # a model-supplied status is rejected by the schema and never written
    res = execute_tool("draft_resolution", {**DRAFT, "status": "APPROVED"}, ctx)
    assert not res.ok
    assert json.loads((tmp_path / "run" / "drafts" / "EX-1.json").read_text())["status"] == "PENDING_APPROVAL"
    evs = [e["event"] for e in events(log)]
    assert "tool_call" in evs and "tool_result" in evs


def test_escalate_writes_record(tmp_path):
    ctx, _ = make_ctx(tmp_path, code="SANC")
    assert execute_tool("escalate", {"exception_id": "EX-1", "reason": "hit", "team": "compliance"}, ctx).ok
    assert (tmp_path / "run" / "escalations" / "EX-1.json").is_file()


def test_read_kb_uses_fixed_lookup(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    res = execute_tool("read_kb", {"exception_code": "../x"}, ctx)
    assert not res.ok and res.blocked_reason
    ok = execute_tool("read_kb", {"exception_code": "SANC"}, ctx)
    assert ok.ok and "never release" in ok.content.lower()


def test_submit_final_returns_output(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    args = {"exception_id": "EX-1", "classification": "FMT", "action_taken": "drafted", "rationale": "r"}
    res = execute_tool("submit_final", args, ctx)
    assert res.ok and json.loads(res.content)["action_taken"] == "drafted"


def test_tools_never_write_outside_out_dir(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    ctx.record = ctx.record.model_copy(update={"exception_id": "../../evil"})
    res = execute_tool("draft_resolution", {**DRAFT, "exception_id": "../../evil"}, ctx)
    assert not res.ok  # path-traversal id refused, not written
    for p in tmp_path.rglob("*.json"):
        assert p.resolve().is_relative_to((tmp_path / "run").resolve())
    assert not (tmp_path.parent / "evil.json").exists()
    assert not (tmp_path / "evil.json").exists()


RAW_ACC = "123456789012"


def test_draft_masks_account_and_name_on_disk(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    args = {**DRAFT, "proposed_action": f"Refund to {RAW_ACC} for Tan Wei Ming",
            "rationale": f"Beneficiary Tan Wei Ming acct {RAW_ACC}"}
    assert execute_tool("draft_resolution", args, ctx).ok
    text = (tmp_path / "run" / "drafts" / "EX-1.json").read_text()
    assert RAW_ACC not in text and "Tan Wei Ming" not in text
    assert "****9012" in text


def test_escalate_masks_account_and_name_on_disk(tmp_path):
    ctx, _ = make_ctx(tmp_path, code="SANC")
    args = {"exception_id": "EX-1", "team": "compliance",
            "reason": f"Hit on Tan Wei Ming, account {RAW_ACC}"}
    assert execute_tool("escalate", args, ctx).ok
    text = (tmp_path / "run" / "escalations" / "EX-1.json").read_text()
    assert RAW_ACC not in text and "Tan Wei Ming" not in text
    assert "****9012" in text


def test_returned_content_is_masked(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    args = {"exception_id": "EX-1", "classification": "FMT", "action_taken": "drafted",
            "rationale": f"for Tan Wei Ming {RAW_ACC}"}
    res = execute_tool("submit_final", args, ctx)
    assert RAW_ACC not in res.content and "Tan Wei Ming" not in res.content


def test_draft_handler_ignores_status_arg(tmp_path):
    from triage.agent.tools import _draft
    ctx, _ = make_ctx(tmp_path)
    _draft({**DRAFT, "status": "APPROVED"}, ctx)
    data = json.loads((tmp_path / "run" / "drafts" / "EX-1.json").read_text())
    assert data["status"] == "PENDING_APPROVAL"
