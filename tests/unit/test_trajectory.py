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
        exception_id="EX-1", payment_ref="PR-20261126001", amount=Decimal("1234567890.50"), currency="SGD",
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


def test_escaped_name_masked(tmp_path):
    from datetime import datetime as dt
    from decimal import Decimal as D

    exc = PaymentException(
        exception_id="EX-2", payment_ref="PR-2", amount=D("1"), currency="SGD",
        debtor_account="1234567890123", beneficiary_account="9876543210987",
        beneficiary_name='Jo "JJ" O\\Neil', error_code="NSF", sanctions_flag=False,
        remarks="r", timestamp=dt(2026, 11, 26),
    )
    _, tmap = tokenise(exc)
    cfg = RunConfig(model_id="m", temperature=0.0, max_tokens=1, prompt_version="v1",
                    prompt_sha256="a", kb_sha256="b", git_commit="c", tool_permissions=[])
    path = tmp_path / "t.jsonl"
    log = TrajectoryLogger(path, "r", "EX-2", cfg, tmap)
    log.write("tool_result", text='Jo "JJ" O\\Neil', nested=[{"k": 'Jo "JJ" O\\Neil'}])
    text = path.read_text()
    assert "JJ" not in text and "Neil" not in text
    assert "NAME_TOKEN_1" in text


def test_header_fields_not_corrupted(tmp_path):
    log, path = _setup(tmp_path)
    log.run_id = "run-12345678901"
    log.write("tool_result", n=1)
    rec = json.loads(path.read_text())
    assert rec["run_id"] == "run-12345678901"
    assert rec["timestamp"][:4].isdigit() and "****" not in rec["timestamp"]


def test_record_values_and_headers_untouched(tmp_path):
    log, path = _setup(tmp_path)
    log.run_id = "run-12345678901"
    log.write(
        "tool_result",
        payment_ref="PR-20261126001",
        amount=Decimal("1234567890.50"),
        ts="2026-11-26T00:00:00",
    )
    rec = json.loads(path.read_text())
    assert rec["run_id"] == "run-12345678901"
    assert rec["payment_ref"] == "PR-20261126001"
    assert rec["amount"] == "1234567890.50"
    assert rec["ts"] == "2026-11-26T00:00:00"
    assert "****" not in rec["timestamp"]


def test_numeric_payload_values_masked(tmp_path):
    log, path = _setup(tmp_path)
    log.write("tool_result", acct=5555666677778888, f=1234567890.12, small=42, flag=True)
    rec = json.loads(path.read_text())
    assert rec["acct"] == "****8888"
    assert "1234567890" not in json.dumps(rec)
    assert rec["small"] == 42 and rec["flag"] is True


def test_unknown_payment_ref_value_masked_at_depth(tmp_path):
    log, path = _setup(tmp_path)
    log.write("tool_result", a={"b": [{"payment_ref": "9999888877776666"}]})
    assert "9999888877776666" not in path.read_text()
    assert "****6666" in path.read_text()


def test_payload_header_collision_rejected(tmp_path):
    log, path = _setup(tmp_path)
    for key in ("run_id", "case_id", "timestamp", "model", "prompt_version", "event"):
        with pytest.raises(ValueError):
            log.write("tool_result", **{key: "x"})
    assert not path.exists()
    log.write("tool_result", step=3, other=1)
    assert json.loads(path.read_text())["step"] == 3
