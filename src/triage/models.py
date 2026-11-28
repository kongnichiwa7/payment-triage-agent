from __future__ import annotations

import hashlib
import subprocess
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

ExceptionCode = Literal["INV_ACC", "NSF", "SANC", "DUP", "FMT"]


class PaymentException(BaseModel):
    exception_id: str
    payment_ref: str
    amount: Decimal
    currency: str
    debtor_account: str
    beneficiary_account: str
    beneficiary_name: str
    error_code: ExceptionCode
    sanctions_flag: bool
    remarks: str
    timestamp: datetime


class FinalOutput(BaseModel):
    exception_id: str
    classification: ExceptionCode
    action_taken: Literal["drafted", "escalated"]
    rationale: str


class RunConfig(BaseModel):
    model_id: str
    # Not sent to the API: claude-sonnet-5-5 and SDK 2.x reject temperature. Recorded as None (model default).
    temperature: float | None = None
    max_tokens: int
    prompt_version: str
    prompt_sha256: str
    kb_sha256: str
    git_commit: str
    tool_permissions: list[str]


def _hash_file(path: Path) -> str:
    if not path.is_file():
        return "missing"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hash_dir(path: Path) -> str:
    if not path.is_dir():
        return "missing"
    h = hashlib.sha256()
    for f in sorted(p for p in path.rglob("*") if p.is_file()):
        h.update(f.relative_to(path).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def _git_commit(cwd: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, check=True
        )
        return out.stdout.strip() or "unknown"
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def load_run_config(path: Path) -> RunConfig:
    path = Path(path).resolve()
    raw = yaml.safe_load(path.read_text())
    root = path.parent.parent  # project root (config/ lives directly under it)
    if raw.get("temperature") is not None:
        raise ValueError(
            "temperature is not supported for this model/SDK (model default sampling is used); "
            "set temperature: null in run_config.yaml"
        )
    return RunConfig(
        model_id=raw["model_id"],
        temperature=None,
        max_tokens=raw["max_tokens"],
        prompt_version=raw["prompt_version"],
        prompt_sha256=_hash_file(root / raw["prompt_path"]),
        kb_sha256=_hash_dir(root / raw["kb_dir"]),
        git_commit=_git_commit(root),
        tool_permissions=list(raw["tool_permissions"]),
    )
