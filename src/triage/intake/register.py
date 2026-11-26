from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, model_validator


class AgentEntry(BaseModel):
    agent_id: str
    owner: str
    backup_owner: str
    tier: Literal["baseline", "enhanced"]
    status: Literal["intake", "approved", "deployed", "under_review", "retired"]
    approved_date: date | None = None
    next_review_date: date | None = None  # approved_date + 90 days
    prompt_version: str = ""
    model_id: str = ""
    knowledge_sources: list[str] = []
    decommission_criteria: str = ""

    @model_validator(mode="after")
    def _set_review(self):
        if self.approved_date is not None:
            self.next_review_date = self.approved_date + timedelta(days=90)
        return self


def upsert_agent(register_path: Path, entry: AgentEntry) -> None:
    register_path = Path(register_path)
    data = {"agents": []}
    if register_path.exists():
        loaded = yaml.safe_load(register_path.read_text())
        if isinstance(loaded, dict):
            data = loaded
    agents = [a for a in (data.get("agents") or []) if a.get("agent_id") != entry.agent_id]
    agents.append(entry.model_dump(mode="json"))
    data["agents"] = agents
    register_path.parent.mkdir(parents=True, exist_ok=True)
    register_path.write_text(yaml.safe_dump(data, sort_keys=False))
