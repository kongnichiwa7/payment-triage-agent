from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from triage.agent.pii import TokenMap, mask_text
from triage.models import RunConfig

ALLOWED_EVENTS = frozenset(
    {
        "run_start",
        "model_response",
        "tool_call",
        "BLOCKED_TOOL_CALL",
        "tool_result",
        "final_output",
        "hitl_decision",
        "STEP_LIMIT",
        "error",
        "run_end",
        "NO_FINAL_OUTPUT",
        "hitl_edit",
    }
)


class TrajectoryLogger:
    def __init__(
        self, path: Path, run_id: str, case_id: str, config: RunConfig, token_map: TokenMap
    ) -> None:
        self.path = Path(path)
        self.run_id = run_id
        self.case_id = case_id
        self._model = config.model_id
        self._prompt_version = config.prompt_version
        self._token_map = token_map  # used only for masking; never written

    def write(self, event: str, step: int | None = None, **payload) -> None:
        if event not in ALLOWED_EVENTS:
            raise ValueError(f"unknown trajectory event: {event!r}")
        record: dict = {"run_id": self.run_id, "case_id": self.case_id}
        if step is not None:
            record["step"] = step
        record.update(
            event=event,
            timestamp=datetime.now(timezone.utc).isoformat(),
            model=self._model,
            prompt_version=self._prompt_version,
        )
        record.update(payload)
        line = mask_text(json.dumps(record, default=str, ensure_ascii=False), self._token_map)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
