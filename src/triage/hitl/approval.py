"""Human approval. The only module allowed to set a draft's status to approved."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from triage.agent.pii import mask_text

Decision = Literal["approve", "reject", "edit"]
_DECIDABLE = frozenset({"PENDING_APPROVAL", "EDITED_PENDING_APPROVAL"})
_STATUS = {"approve": "APPROVED", "reject": "REJECTED", "edit": "EDITED_PENDING_APPROVAL"}


def decide(draft_path: Path, decision: Decision, reviewer: str, new_text: str | None, logger) -> None:
    if not reviewer or not reviewer.strip():
        raise ValueError("reviewer name is required")
    if decision not in _STATUS:
        raise ValueError(f"unknown decision: {decision!r}")
    if decision == "edit" and not (new_text and new_text.strip()):
        raise ValueError("edit requires new_text")
    reviewer = reviewer.strip()
    draft_path = Path(draft_path)
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    prev_status = draft.get("status")
    if prev_status not in _DECIDABLE:
        raise ValueError(f"draft is not pending approval (status={prev_status!r})")
    decided_at = datetime.now(timezone.utc).isoformat()

    if decision == "edit":
        old = draft.get("proposed_action", "")
        new = mask_text(new_text, logger.token_map)
        draft["proposed_action"] = new
        logger.write("hitl_edit", reviewer=reviewer, old_text=old, new_text=new)

    draft["status"] = _STATUS[decision]
    draft["reviewer"] = reviewer
    draft["decided_at"] = decided_at
    draft_path.write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.write("hitl_decision", decision=decision, prev_status=prev_status, reviewer=reviewer, decided_at=decided_at,
                 exception_id=draft.get("exception_id"))
