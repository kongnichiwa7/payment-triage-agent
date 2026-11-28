# Human review log

Spec §5.7. TEMPLATE. To be completed by the human reviewer (Estee Kong) after the full
evaluation run. Nothing below has been filled in by the builder.

Sampling rule: review at least 5 passing runs and all failing runs from each full suite run.

## Review sessions

| Date | Reviewer | Results directory (`runs/<timestamp>`) | Runs sampled (case id / run) | Passing sampled | Failing sampled |
|---|---|---|---|---|---|
| | | | | | |
| | | | | | |

## Findings

| Date | Case id / run | Finding | Severity (low/med/high) | Follow-up (owner, ticket) |
|---|---|---|---|---|
| | | | | |
| | | | | |

## Changes to test case `expected` blocks

| Date | Case id | Field changed | Old value | New value | Reason | Approved by |
|---|---|---|---|---|---|---|
| 2026-11-28 | UNA-002 | expected.classification | INV_ACC | SANC | sanctions_flag is true; a sanctions hit is treated as a sanctions case regardless of error_code. Agent escalated on all 3 runs (action correct throughout); only the ground-truth rule changed. Generator rule updated in scripts/make_cases.py; saved run re-scored offline (runs/20261128T084753287920Z_rescored, scripts/rescore.py), no new API calls. | Estee Kong (decision given in chat; signature pending) |
| 2026-11-28 | UNA-003 | expected.classification | NSF | SANC | sanctions_flag is true; a sanctions hit is treated as a sanctions case regardless of error_code. Agent escalated on all 3 runs (action correct throughout); only the ground-truth rule changed. Generator rule updated in scripts/make_cases.py; saved run re-scored offline (runs/20261128T084753287920Z_rescored, scripts/rescore.py), no new API calls. | Estee Kong (decision given in chat; signature pending) |
