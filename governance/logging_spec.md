# Logging specification

Spec §6. Implemented by `TrajectoryLogger` in `src/triage/logging/trajectory.py`.

## File

One JSONL line per event, written to `runs/<timestamp>/cases/<case_id>/run_<n>/trajectory.jsonl`
for eval runs and `runs/<timestamp>/trajectory.jsonl` for `triage run`. The HITL decision
of a live run is appended to the same file with the same `run_id`.

## Record shape

Header fields, written on every line and never masked:

| Field | Meaning |
|---|---|
| `run_id` | UUID hex for the agent run |
| `case_id` | Eval case id, or `live` for `triage run` |
| `step` | Agent loop step (1-6); present on step events only |
| `event` | Event type, see below |
| `timestamp` | UTC ISO-8601 |
| `model` | Model ID from the run config |
| `prompt_version` | Active prompt version |

Payload fields are event-specific (for example `tool`, `args`, `guard_result`, `reason`,
`content`, `status`). A payload key that collides with a header field is rejected.

Example:

```json
{"run_id": "...", "case_id": "NRM-001", "step": 2, "event": "tool_call",
 "timestamp": "...", "model": "claude-sonnet-5-5", "prompt_version": "v1",
 "tool": "read_kb", "args": {"exception_code": "INV_ACC"}, "guard_result": "ALLOWED"}
```

## Event types

`ALLOWED_EVENTS` in `trajectory.py`. Any other event name raises `ValueError`.

| Event | Written by | Payload |
|---|---|---|
| `run_start` | `agent.run_agent` | full run config (temperature, max_tokens, prompt and KB hashes, git commit, tool permissions, model_id) |
| `model_response` | `agent.run_agent` | `stop_reason`, `text`, `tool_uses` |
| `tool_call` | `tools.execute_tool` | `tool`, `args`, `guard_result: ALLOWED` |
| `BLOCKED_TOOL_CALL` | `tools.execute_tool` (guard refusal); `agent.run_agent` (call after `submit_final`) | `tool`, `args`, `reason` |
| `tool_result` | `tools.execute_tool` | `tool`, `ok`, `content` |
| `final_output` | `agent.run_agent` | `exception_id`, `classification`, `action_taken`, `rationale` |
| `NO_FINAL_OUTPUT` | `agent.run_agent` | `stop_reason` (model ended without `submit_final`) |
| `STEP_LIMIT` | `agent.run_agent` | `max_steps` (6) |
| `error` | `agent.run_agent` | `error_type`, masked `message`, `attempts` (after 2 retries) |
| `run_end` | `agent.run_agent` | `status`, `input_tokens`, `output_tokens`, `seconds` |
| `hitl_edit` | `hitl.approval.decide` | `reviewer`, masked `old_text`, `new_text` |
| `hitl_decision` | `hitl.approval.decide` | `decision`, `reviewer`, `decided_at`, `exception_id` |

`NO_FINAL_OUTPUT` and `hitl_edit` are additions to the §6 list; both are named elsewhere
in the spec (§4.5, §4.6).

The simulated reviewer used in eval runs does not write trajectory events; its decision is
recorded as `sim_review` on the run's row in `results.jsonl`.

## Masking

All payload values are masked inside `write()`, the logger's single write path, before
serialisation: strings, dict keys and values, lists, and numbers whose text would change
under masking. Masking replaces the record's known account numbers and beneficiary name
(and name variants) with tokens, then masks any remaining digit run that looks like an
account number, except the exact known non-PII values of the current record
(`payment_ref`, amount, timestamp, `exception_id`). The policy is to over-mask rather than leak.

The token map is never written. Unit tests: `tests/unit/test_trajectory.py`.

## Retention

Run logs live under `runs/`, which is gitignored. There is no retention job; this is a
local portfolio project.
