from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal

import pytest

from triage.agent.pii import tokenise
from triage.logging.trajectory import TrajectoryLogger
from triage.models import PaymentException, RunConfig


def _setup(tmp_path):
    exc = PaymentException(
        exception_id="EX-1", payment_ref="PR-1", amount=Decimal("10"), currency="SGD",
        debtor_account="1234567890123", beneficiary_account="9876543210987",
        beneficiary_name="Tan Wei Ming", error_code="NSF", sanctions_flag=False,
        remarks="r", timestamp=datetime(2026, 11, 26),
    )
    _, tmap = tokenise(exc)
    cfg = RunConfig(
        model_id="m", temperature=0.0, max_tokens=10, prompt_version="v1",
        prompt_sha256="a", kb_sha256="b", git_commit="c", tool_permissions=[],
    )
    path = tmp_path / "runs" / "t" / "trajectory.jsonl"
    return TrajectoryLogger(path, "run-1", "EX-1", cfg, tmap), path


def test_logger_masks_tool_result_payload(tmp_path):
    log, path = _setup(tmp_path)
    log.write("tool_result", step=2, result={"acct": "1234567890123", "who": "Tan Wei Ming"})
    text = path.read_text()
    assert "1234567890123" not in text
    assert "Tan Wei Ming" not in text
    assert "****0123" in text
    rec = json.loads(text.splitlines()[0])
    assert rec["event"] == "tool_result" and rec["step"] == 2
    assert rec["run_id"] == "run-1" and rec["case_id"] == "EX-1"
    assert rec["model"] == "m" and rec["prompt_version"] == "v1" and rec["timestamp"]


def test_token_map_never_written_to_log(tmp_path):
    log, path = _setup(tmp_path)
    log.write("run_start")
    log.write("model_response", text="hi")
    text = path.read_text()
    assert "TokenMap" not in text
    assert "9876543210987" not in text and "Tan Wei Ming" not in text
    assert len(text.splitlines()) == 2


def test_unknown_event_rejected(tmp_path):
    log, path = _setup(tmp_path)
    with pytest.raises(ValueError):
        log.write("bogus")
    assert not path.exists()


def test_extra_event_types_allowed(tmp_path):
    log, path = _setup(tmp_path)
    log.write("NO_FINAL_OUTPUT")
    log.write("hitl_edit", old="a 1234567890123", new="b")
    assert "1234567890123" not in path.read_text()
