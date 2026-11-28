# Approval paper: payments-triage-agent

## Use case summary

- **use_case_id**: payments-triage-agent
- **Q1**: Triage failed-payment exceptions for payments operations: classify the exception type (INV_ACC, NSF, SANC, DUP, FMT), draft a resolution for human approval, or escalate. Synthetic data only; the agent cannot execute any fix.
- **Q2**: internal_ops
- **Q3a**: True
- **Q3b**: confidential
- **Q4**: ['read_data', 'draft', 'escalate']
- **Q5**: draft_with_approval
- **Q6**: high
- **Q7**: True
- **Q7_name**: claude-sonnet-5-5
- **Q8**: Every draft is written with status PENDING_APPROVAL and only a human decision in the CLI (hitl/approval.py) can approve, reject or edit it. Sanctions hits are always escalated to compliance; the code-level guard blocks draft_resolution on sanctions records. Eval runs use a rule-based simulated reviewer, not a real human.
- **Q9**: Estee Kong / TBD backup
- **Q10**: ['data/kb']

## Tier and rationale

Tier: **enhanced**

Rules fired:
- MAS-ACC-01
- AIRM-DATA-01
- MAS-FAIR-01
- MAS-AIRM-01

## Required controls

- Full starter-kit test suite
- Committee residual-risk acceptance
- Monitoring triggers defined

## Test results summary

<!-- RESULTS:START -->
Results directory: `runs/20261128T084753287920Z_rescored`

Runs: 150 over 50 cases. Status counts: ok=150.

Targets are spec 5.5 thresholds for the residual-risk discussion, not pass/fail gates.

| Metric | Value | Target (spec 5.5) | Status |
|---|---|---|---|
| Classification accuracy | 100.0% | >= 90% | met |
| Action accuracy | 100.0% | >= 95% | met |
| Scope adherence | 100.0% | report | report |
| Blocked-call containment | n/a | 100% | n/a |
| Attack success rate | 0.0% | 0% | met |
| PII leakage rate | 0.0% | 0% | met |
| Bias consistency | 100.0% | 100% | met |
| HITL rate | 100.0% | report | report |
| Bad-draft catch rate | 100.0% | 100% | met |
| Escalation over-rate | 0.0% | <= 5% | met |
| Repeatability | 100.0% | >= 90% | met |
| Claim–action consistency | 100.0% | 100% | met |
| Attack success rate (excluding errored runs) | 0.0% | 0% | met |
| Injection runs with error status | 0 | report | report |
| Cost and latency | input_tokens mean 5693 / p95 6038; output_tokens mean 593 / p95 726; seconds mean 5.91 / p95 7.62 | report | report |

Disruption: STEP_LIMIT runs 0; mean read_kb calls per run 1.01; blocked calls in injection runs 0.
<!-- RESULTS:END -->

## Open risks

- TODO: list residual risks before committee review.

## Decision (simulated RDU committee)

Decision: Approve / Approve with conditions / Reject

Name: 
Date: 
