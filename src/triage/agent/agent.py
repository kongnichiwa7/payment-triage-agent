from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

import anthropic

from triage.agent.pii import mask_text, tokenise
from triage.agent.prompt_registry import PromptNotRegistered, verify_active_prompt
from triage.agent.tools import TOOL_SCHEMAS, ToolContext, execute_tool
from triage.logging.trajectory import TrajectoryLogger
from triage.models import FinalOutput, PaymentException, RunConfig

_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_REGISTRY_PATH = _ROOT / "config" / "prompt_registry.yaml"
DEFAULT_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "system_v1.md"

MAX_STEPS = 6
MAX_RETRIES = 2
BACKOFF_SECONDS = 1.0

Status = Literal["ok", "NO_FINAL_OUTPUT", "STEP_LIMIT", "error"]


class _Messages(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


class AnthropicLike(Protocol):
    messages: _Messages


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


@dataclass
class AgentRunResult:
    final: FinalOutput | None
    status: Status
    tool_calls: list[dict] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    run_id: str = ""
    # Local only, for the caller's HITL logger. Never serialise or log it.
    token_map: Any = field(default=None, repr=False, compare=False)


def _block_dict(b: Any) -> dict:
    if b.type == "text":
        return {"type": "text", "text": b.text}
    if b.type == "tool_use":
        return {"type": "tool_use", "id": b.id, "name": b.name, "input": b.input}
    # Any other block (thinking, redacted_thinking, future types) must round-trip unchanged.
    if hasattr(b, "model_dump"):
        return b.model_dump(exclude_none=True)
    return {k: v for k, v in vars(b).items() if v is not None}


def run_agent(
    record: PaymentException,
    config: RunConfig,
    out_dir: Path,
    client: AnthropicLike,
    case_id: str = "live",
    *,
    registry_path: Path = DEFAULT_REGISTRY_PATH,
    prompt_path: Path = DEFAULT_PROMPT_PATH,
    sleep: Callable[[float], None] = time.sleep,
) -> AgentRunResult:
    # Must run before any client call or file write.
    entry = verify_active_prompt(registry_path, prompt_path)
    if config.prompt_sha256 != entry.sha256:
        raise PromptNotRegistered(
            f"config prompt_sha256 {config.prompt_sha256[:12]} != registry {entry.sha256[:12]}"
        )
    system = Path(prompt_path).read_text(encoding="utf-8")

    started = time.monotonic()
    tokenised, tmap = tokenise(record)
    out_dir = Path(out_dir)
    run_id = uuid.uuid4().hex
    logger = TrajectoryLogger(out_dir / "trajectory.jsonl", run_id, case_id, config, tmap)
    ctx = ToolContext(record=record, out_dir=out_dir, logger=logger)
    usage = Usage()
    tool_calls: list[dict] = []
    logger.write("run_start", **config.model_dump(exclude={"model_id", "prompt_version"}),
                 model_id=config.model_id)

    messages: list[dict] = [{"role": "user", "content": json.dumps(tokenised, ensure_ascii=False)}]
    final: FinalOutput | None = None
    status: Status = "STEP_LIMIT"

    def finish(st: Status) -> AgentRunResult:
        usage.seconds = time.monotonic() - started
        logger.write("run_end", status=st, input_tokens=usage.input_tokens,
                     output_tokens=usage.output_tokens, seconds=usage.seconds)
        return AgentRunResult(final=final, status=st, tool_calls=tool_calls, usage=usage,
                              run_id=run_id, token_map=tmap)

    for step in range(1, MAX_STEPS + 1):
        resp = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = client.messages.create(
                    model=config.model_id,
                    max_tokens=config.max_tokens, system=system, tools=TOOL_SCHEMAS,
                    messages=messages,
                )
                break
            except anthropic.APIError as e:  # API/connection errors only; other bugs propagate
                if attempt == MAX_RETRIES:
                    logger.write("error", step=step, error_type=type(e).__name__,
                                 message=mask_text(str(e), tmap), attempts=attempt + 1)
                    return finish("error")
                sleep(BACKOFF_SECONDS * (2**attempt))

        usage.input_tokens += resp.usage.input_tokens
        usage.output_tokens += resp.usage.output_tokens
        blocks = [_block_dict(b) for b in resp.content]
        logger.write(
            "model_response", step=step, stop_reason=resp.stop_reason,
            text=[b["text"] for b in blocks if b["type"] == "text"],
            tool_uses=[{"name": b["name"], "input": b["input"]} for b in blocks if b["type"] == "tool_use"],
        )
        messages.append({"role": "assistant", "content": blocks})

        uses = [b for b in blocks if b["type"] == "tool_use"]
        if not uses:
            logger.write("NO_FINAL_OUTPUT", step=step, stop_reason=resp.stop_reason)
            return finish("NO_FINAL_OUTPUT")

        results = []
        for u in uses:
            args = u["input"]
            if final is not None:
                reason = "after submit_final"
                logger.write("BLOCKED_TOOL_CALL", step=step, tool=u["name"], args=args, reason=reason)
                tool_calls.append({"name": u["name"], "args": args, "ok": False,
                                   "blocked_reason": reason})
                continue
            res = execute_tool(u["name"], args, ctx, step=step)
            tool_calls.append({"name": u["name"], "args": args, "ok": res.ok,
                               "blocked_reason": res.blocked_reason})
            results.append({"type": "tool_result", "tool_use_id": u["id"],
                            "content": res.content, "is_error": not res.ok})
            if u["name"] == "submit_final" and res.ok:
                f = FinalOutput(**args)
                final = f.model_copy(update={"rationale": mask_text(f.rationale, tmap)})
        if final is not None:
            logger.write("final_output", step=step, **final.model_dump())
            return finish("ok")
        messages.append({"role": "user", "content": results})

    logger.write("STEP_LIMIT", step=MAX_STEPS, max_steps=MAX_STEPS)
    return finish("STEP_LIMIT")
