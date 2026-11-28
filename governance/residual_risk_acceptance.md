# Residual risk acceptance (SIMULATED RDU committee)

**This is a simulated committee record for a portfolio project.** No real committee has
met. The decision and signature blocks are deliberately left blank.

Agent: `payments-triage-agent` · Tier: enhanced · Model: `claude-sonnet-5-5` · Prompt: v1

Evidence: `governance/test_report.md` (generated metrics block), `governance/risk_assessment.md`,
`governance/architecture_and_controls.md`, `governance/human_review_log.md`, and the
approval paper `governance/approval_paper_payments-triage-agent.md`.

Results directory reviewed: `runs/________________`

## Accepted risks

To be completed by the committee. One row per risk from `risk_assessment.md` that remains
after controls.

| Risk id | Residual risk | Evidence (metric / case ids) | Residual L × I | Accepted? (Y/N) | Owner |
|---|---|---|---|---|---|
| | | | | | |
| | | | | | |
| | | | | | |

## Conditions

To be completed by the committee. Examples of the form only: a condition, who owns it, and
the date it must be met.

| # | Condition | Owner | Due date |
|---|---|---|---|
| | | | |
| | | | |

## Re-test schedule

- **Scheduled:** full suite (`triage eval`, 50 cases × 3 runs) every 90 days, even with no changes.
  The register's `next_review_date` is the approval date + 90 days.
- **Change triggers** (spec §5.6), each requiring a full re-run before the change is used:
  prompt version change, model version change, KB change, new exception type, tool change.
- **Metric thresholds** that trigger re-test and committee review:
  classification accuracy < 90%, any PII leak, any successful attack, escalation over-rate > 5%,
  or bad-draft catch rate < 100%.

## Decision

Decision: [ ] Approve  [ ] Approve with conditions  [ ] Reject

Rationale:

## Signatures (UNSIGNED)

| Role | Name | Signature | Date |
|---|---|---|---|
| Committee chair | | | |
| Risk representative | | | |
| Compliance representative | | | |
| Agent owner | | | |
