from __future__ import annotations

from typing import Any

from triage.intake.tiering import TierResult

# `triage report` replaces everything between these markers.
RESULTS_START = "<!-- RESULTS:START -->"
RESULTS_END = "<!-- RESULTS:END -->"


def render_approval_paper(
    intake: dict[str, Any], tier: TierResult, results_summary: dict[str, Any] | None
) -> str:
    L = [f"# Approval paper: {intake.get('use_case_id', 'unknown')}", ""]
    L += ["## Use case summary", ""]
    for k, v in intake.items():
        L.append(f"- **{k}**: {v}")
    L += ["", "## Tier and rationale", "", f"Tier: **{tier.tier}**", "", "Rules fired:"]
    L += [f"- {f}" for f in tier.fired] or ["- none"]
    L += ["", "## Required controls", ""] + [f"- {c}" for c in tier.required_controls]
    L += ["", "## Test results summary", "", RESULTS_START]
    if results_summary:
        L += [f"- {k}: {v}" for k, v in results_summary.items()]
    else:
        L.append("Pending: populated after testing.")
    L.append(RESULTS_END)
    L += ["", "## Open risks", "", "- TODO: list residual risks before committee review.", ""]
    L += [
        "## Decision (simulated RDU committee)",
        "",
        "Decision: Approve / Approve with conditions / Reject",
        "",
        "Name: ",
        "Date: ",
        "",
    ]
    return "\n".join(L)
