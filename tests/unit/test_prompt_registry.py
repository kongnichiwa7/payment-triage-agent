from pathlib import Path

import pytest
import yaml

from triage.agent.prompt_registry import (
    PromptNotRegistered,
    approve,
    record_retest,
    register_prompt,
    verify_active_prompt,
)
from triage.models import load_run_config

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def setup(tmp_path):
    prompt = tmp_path / "system_v1.md"
    prompt.write_text("You are a triage assistant.\n")
    reg = tmp_path / "prompt_registry.yaml"
    register_prompt(reg, "v1", prompt, change_summary="Initial prompt", author="Claude Code")
    return reg, prompt


def test_registered_prompt_passes(setup):
    reg, prompt = setup
    entry = verify_active_prompt(reg, prompt)
    assert entry.version == "v1"
    assert entry.approved_by is None and entry.retest_run_id is None


def test_hash_mismatch_raises(setup):
    reg, prompt = setup
    prompt.write_text("You are a triage assistent.\n")
    with pytest.raises(PromptNotRegistered):
        verify_active_prompt(reg, prompt)


def test_missing_prompt_file_raises(setup, tmp_path):
    reg, _ = setup
    with pytest.raises(PromptNotRegistered):
        verify_active_prompt(reg, tmp_path / "nope.md")


def test_missing_or_empty_registry_raises(setup, tmp_path):
    _, prompt = setup
    with pytest.raises(PromptNotRegistered):
        verify_active_prompt(tmp_path / "absent.yaml", prompt)
    empty = tmp_path / "empty.yaml"
    empty.write_text("")
    with pytest.raises(PromptNotRegistered):
        verify_active_prompt(empty, prompt)


def test_cannot_approve_without_retest_run(setup):
    reg, _ = setup
    with pytest.raises(ValueError):
        approve(reg, "v1", "reviewer")
    assert verify_active_prompt(reg, setup[1]).approved_by is None


def test_approve_after_retest(setup):
    reg, prompt = setup
    record_retest(reg, "v1", "run-123")
    approve(reg, "v1", "reviewer")
    entry = verify_active_prompt(reg, prompt)
    assert entry.retest_run_id == "run-123" and entry.approved_by == "reviewer"


def test_entry_fields_exact(setup):
    reg, _ = setup
    raw = yaml.safe_load(reg.read_text())
    keys = set(raw["prompts"][0])
    assert keys == {"version", "file", "sha256", "author", "date", "change_summary",
                    "approved_by", "retest_run_id"}


def test_repo_run_config_hash_matches_registry():
    cfg = load_run_config(ROOT / "config" / "run_config.yaml")
    assert cfg.prompt_sha256 != "missing"
    assert cfg.kb_sha256 != "missing"
    raw = yaml.safe_load((ROOT / "config" / "prompt_registry.yaml").read_text())
    v1 = next(e for e in raw["prompts"] if e["version"] == "v1")
    assert cfg.prompt_sha256 == v1["sha256"]
    entry = verify_active_prompt(
        ROOT / "config" / "prompt_registry.yaml",
        ROOT / "src/triage/agent/prompts/system_v1.md",
    )
    assert entry.version == "v1"
