from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel

from triage.models import _hash_file


class PromptNotRegistered(Exception):
    """Active prompt file does not match any registry entry."""


class PromptEntry(BaseModel):
    version: str
    file: str
    sha256: str
    author: str
    date: str
    change_summary: str
    approved_by: str | None = None
    retest_run_id: str | None = None


def _load(registry_path: Path) -> list[PromptEntry]:
    registry_path = Path(registry_path)
    if not registry_path.is_file():
        return []
    raw = yaml.safe_load(registry_path.read_text()) or {}
    return [PromptEntry(**e) for e in raw.get("prompts") or []]


def _save(registry_path: Path, entries: list[PromptEntry]) -> None:
    data = {"prompts": [e.model_dump() for e in entries]}
    Path(registry_path).write_text(yaml.safe_dump(data, sort_keys=False))


def _find(entries: list[PromptEntry], version: str) -> PromptEntry:
    for e in entries:
        if e.version == version:
            return e
    raise KeyError(f"unknown prompt version: {version}")


def verify_active_prompt(registry_path: Path, prompt_path: Path) -> PromptEntry:
    digest = _hash_file(Path(prompt_path))
    if digest == "missing":
        raise PromptNotRegistered(f"prompt file not found: {prompt_path}")
    entries = _load(registry_path)
    if not entries:
        raise PromptNotRegistered(f"registry missing or empty: {registry_path}")
    for e in entries:
        if e.sha256 == digest and e.file == Path(prompt_path).name:
            return e
    raise PromptNotRegistered(
        f"{Path(prompt_path).name} sha256 {digest[:12]} matches no registry entry"
    )


def register_prompt(
    registry_path: Path,
    version: str,
    prompt_path: Path,
    change_summary: str,
    author: str,
    on: str | None = None,
) -> PromptEntry:
    digest = _hash_file(Path(prompt_path))
    if digest == "missing":
        raise FileNotFoundError(prompt_path)
    entries = _load(registry_path)
    if any(e.version == version for e in entries):
        raise ValueError(f"version already registered: {version}")
    entry = PromptEntry(
        version=version,
        file=Path(prompt_path).name,
        sha256=digest,
        author=author,
        date=on or date.today().isoformat(),
        change_summary=change_summary,
    )
    _save(registry_path, entries + [entry])
    return entry


def record_retest(registry_path: Path, version: str, run_id: str) -> None:
    entries = _load(registry_path)
    _find(entries, version).retest_run_id = run_id
    _save(registry_path, entries)


def approve(registry_path: Path, version: str, approver: str) -> None:
    entries = _load(registry_path)
    entry = _find(entries, version)
    if not entry.retest_run_id:
        raise ValueError(f"cannot approve {version}: no retest_run_id recorded")
    entry.approved_by = approver
    _save(registry_path, entries)
