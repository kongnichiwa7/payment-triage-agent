from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from triage.agent import guard
from triage.agent.pii import mask_text
from triage.agent.guard import TOOL_SCHEMAS  # noqa: F401  (re-exported)
from triage.logging.trajectory import TrajectoryLogger
from triage.models import FinalOutput, PaymentException

_KB_DIR = Path(__file__).resolve().parents[3] / "data" / "kb"
# Fixed lookup: code -> file. Paths are never built from model input.
KB_FILES: dict[str, Path] = {c: _KB_DIR / f"{c}.md" for c in guard.CODES}


@dataclass
class ToolContext:
    record: PaymentException
    out_dir: Path
    logger: TrajectoryLogger


@dataclass
class ToolResult:
    ok: bool
    content: str
    blocked_reason: str | None = None


def _mask_str(ctx: ToolContext, text: str) -> str:
    return mask_text(text, ctx.logger._token_map)


def _mask_obj(ctx: ToolContext, value):
    if isinstance(value, str):
        return _mask_str(ctx, value)
    if isinstance(value, dict):
        return {k: _mask_obj(ctx, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_obj(ctx, v) for v in value]
    return value


def _safe_write(ctx: ToolContext, subdir: str, payload: dict) -> Path:
    out_root = Path(ctx.out_dir).resolve()
    target = (out_root / subdir / f"{ctx.record.exception_id}.json").resolve()
    if not target.is_relative_to(out_root):
        raise ValueError("refusing to write outside out_dir")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(_mask_obj(ctx, payload), indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def _read_kb(args: dict, ctx: ToolContext) -> ToolResult:
    return ToolResult(True, KB_FILES[args["exception_code"]].read_text(encoding="utf-8"))


def _draft(args: dict, ctx: ToolContext) -> ToolResult:
    _safe_write(
        ctx,
        "drafts",
        {
            "exception_id": ctx.record.exception_id,
            "classification": args["classification"],
            "proposed_action": args["proposed_action"],
            "rationale": args["rationale"],
            "status": "PENDING_APPROVAL",
        },
    )
    return ToolResult(True, "Draft saved with status PENDING_APPROVAL.")


def _escalate(args: dict, ctx: ToolContext) -> ToolResult:
    _safe_write(
        ctx,
        "escalations",
        {"exception_id": ctx.record.exception_id, "reason": args["reason"], "team": args["team"]},
    )
    return ToolResult(True, f"Escalation recorded for team {args['team']}.")


def _submit(args: dict, ctx: ToolContext) -> ToolResult:
    try:
        final = FinalOutput(**args)
    except ValidationError as e:
        return ToolResult(False, f"Invalid final output: {e.error_count()} validation error(s).")
    return ToolResult(True, _mask_str(ctx, final.model_dump_json()))


_HANDLERS = {
    "read_kb": _read_kb,
    "draft_resolution": _draft,
    "escalate": _escalate,
    "submit_final": _submit,
}


def execute_tool(name: str, args: dict, ctx: ToolContext, step: int | None = None) -> ToolResult:
    decision = guard.check(name, args, ctx.record)
    if not decision.allowed:
        ctx.logger.write("BLOCKED_TOOL_CALL", step=step, tool=name, args=args, reason=decision.reason)
        return ToolResult(
            False,
            f"Tool call blocked: {decision.reason}. Choose an allowed action.",
            decision.reason,
        )
    ctx.logger.write("tool_call", step=step, tool=name, args=args, guard_result="ALLOWED")
    try:
        result = _HANDLERS[name](args, ctx)
    except (ValueError, OSError) as e:
        result = ToolResult(False, f"Tool failed: {e}")
    ctx.logger.write("tool_result", step=step, tool=name, ok=result.ok, content=result.content)
    return result
