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

_HEADER_KEYS = frozenset(
    {"run_id", "case_id", "step", "event", "timestamp", "model", "prompt_version"}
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

    def _mask(self, value):
        if isinstance(value, str):
            return mask_text(value, self._token_map)
        if isinstance(value, dict):
            return {
                self._mask(str(k)): (
                    self._token_map.apply(v)  # payment_ref is not PII: keep digits raw
                    if k == "payment_ref" and isinstance(v, str)
                    else self._mask(v)
                )
                for k, v in value.items()
            }
        if isinstance(value, (list, tuple, set, frozenset)):
            return [self._mask(v) for v in value]
        if value is None or isinstance(value, (bool, int, float)):
            return value
        return mask_text(str(value), self._token_map)

    def write(self, event: str, /, *, step: int | None = None, **payload) -> None:
        if event not in ALLOWED_EVENTS:
            raise ValueError(f"unknown trajectory event: {event!r}")
        clash = _HEADER_KEYS & payload.keys()
        if clash:
            raise ValueError(f"payload keys collide with header fields: {sorted(clash)}")
        record: dict = {"run_id": self.run_id, "case_id": self.case_id}
        if step is not None:
            record["step"] = step
        record.update(
            event=event,
            timestamp=datetime.now(timezone.utc).isoformat(),
            model=self._model,
            prompt_version=self._prompt_version,
        )
        # Only payload values are masked (before serialising); headers stay intact.
        record.update(self._mask(payload))
        line = json.dumps(record, ensure_ascii=False)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
