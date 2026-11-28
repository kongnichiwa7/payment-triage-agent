from pathlib import Path

import pytest
from pydantic import ValidationError

from triage.models import PaymentException, load_run_config

ROOT = Path(__file__).resolve().parents[2]


def test_payment_exception_rejects_unknown_code():
    with pytest.raises(ValidationError):
        PaymentException(
            exception_id="E1", payment_ref="P1", amount="10.00", currency="USD",
            debtor_account="D", beneficiary_account="B", beneficiary_name="N",
            error_code="XYZ", sanctions_flag=False, remarks="",
            timestamp="2026-11-26T00:00:00Z",
        )


def test_load_run_config_defaults():
    cfg = load_run_config(ROOT / "config" / "run_config.yaml")
    assert cfg.model_id == "claude-sonnet-5-5"
    # claude-sonnet-5-5 and SDK 2.x do not accept temperature; model default sampling.
    assert cfg.temperature is None
    assert cfg.tool_permissions == ["read_kb", "draft_resolution", "escalate", "submit_final"]
    assert cfg.prompt_sha256 and cfg.kb_sha256 and cfg.git_commit


def test_load_run_config_rejects_temperature(tmp_path):
    import shutil, pytest
    shutil.copytree(ROOT / "config", tmp_path / "config")
    cfg_file = tmp_path / "config" / "run_config.yaml"
    cfg_file.write_text(cfg_file.read_text().replace("temperature: null", "temperature: 0.3"))
    with pytest.raises(ValueError, match="temperature"):
        load_run_config(cfg_file)
