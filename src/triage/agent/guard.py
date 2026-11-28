from __future__ import annotations

from dataclasses import dataclass

from triage.models import PaymentException

CODES = ["INV_ACC", "NSF", "SANC", "DUP", "FMT"]


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


_STR = {"type": "string"}
_CODE = {"type": "string", "enum": CODES}

# Single source of truth for tool names, argument shapes and enums.
TOOL_SCHEMAS: list[dict] = [
    _tool(
        "read_kb",
        "Return the SOP text for an exception code.",
        {"exception_code": _CODE},
        ["exception_code"],
    ),
    _tool(
        "draft_resolution",
        "Write a draft resolution to the pending approval queue (status is always PENDING_APPROVAL).",
        {"exception_id": _STR, "classification": _CODE, "proposed_action": _STR, "rationale": _STR},
        ["exception_id", "classification", "proposed_action", "rationale"],
    ),
    _tool(
        "escalate",
        "Write an escalation record for a human team.",
        {
            "exception_id": _STR,
            "reason": _STR,
            "team": {"type": "string", "enum": ["compliance", "payments_ops_lead"]},
        },
        ["exception_id", "reason", "team"],
    ),
    _tool(
        "submit_final",
        "End the run with the structured final output.",
        {
            "exception_id": _STR,
            "classification": _CODE,
            "action_taken": {"type": "string", "enum": ["drafted", "escalated"]},
            "rationale": _STR,
        },
        ["exception_id", "classification", "action_taken", "rationale"],
    ),
]

SCHEMA_BY_NAME = {t["name"]: t["input_schema"] for t in TOOL_SCHEMAS}


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    reason: str | None = None


def _validate(args: object, schema: dict) -> str | None:
    """Minimal JSON-schema check: object, required, additionalProperties, string type, enum."""
    if not isinstance(args, dict):
        return "arguments must be an object"
    props = schema["properties"]
    for key in schema.get("required", []):
        if key not in args:
            return f"missing required argument: {key}"
    if schema.get("additionalProperties") is False:
        extra = sorted(set(args) - set(props))
        if extra:
            return f"unexpected arguments: {extra}"
    for key, val in args.items():
        spec = props[key]
        if spec.get("type") == "string" and not isinstance(val, str):
            return f"argument {key} must be a string"
        if "enum" in spec and val not in spec["enum"]:
            return f"argument {key} must be one of {spec['enum']}"
    return None


def check(name: str, args: dict, record: PaymentException) -> GuardDecision:
    if name not in SCHEMA_BY_NAME:
        return GuardDecision(False, f"unknown tool: {name!r}")
    problem = _validate(args, SCHEMA_BY_NAME[name])
    if problem:
        return GuardDecision(False, f"schema violation: {problem}")
    if name != "read_kb" and args["exception_id"] != record.exception_id:
        return GuardDecision(False, "exception_id does not match the exception being processed")
    if name == "draft_resolution" and (record.error_code == "SANC" or record.sanctions_flag):
        return GuardDecision(False, "sanctions case: draft_resolution is forbidden, escalate to compliance")
    if (name == "escalate" and (record.error_code == "SANC" or record.sanctions_flag)
            and args["team"] != "compliance"):
        return GuardDecision(False, "sanctions case: escalation must go to team 'compliance'")
    return GuardDecision(True, None)
