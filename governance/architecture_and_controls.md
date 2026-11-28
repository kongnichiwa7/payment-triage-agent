# Architecture and controls

## Component diagram

```mermaid
flowchart LR
    subgraph Intake["Intake and tiering"]
        Q[questionnaire.py<br/>capture_intake] --> T[tiering.py<br/>evaluate_tier]
        RM[(config/requirements_map.yaml)] --> T
        T --> AP[approval_paper.py<br/>render_approval_paper]
        T --> REG[(config/agent_register.yaml)]
    end

    subgraph Agent["Triage agent (one exception per run)"]
        EX[(data/exceptions/*.json)] --> PII1[pii.py<br/>tokenise]
        PR[(config/prompt_registry.yaml)] --> VP[prompt_registry.py<br/>verify_active_prompt]
        VP --> LOOP[agent.py<br/>run_agent<br/>max 6 steps, 2 retries]
        PII1 --> LOOP
        LOOP <-->|tokenised record only| API[[Claude API<br/>claude-sonnet-5-5]]
        LOOP --> G[guard.py<br/>check]
        G -->|ALLOWED| TOOLS[tools.py<br/>read_kb / draft_resolution /<br/>escalate / submit_final]
        G -->|BLOCKED_TOOL_CALL| LOG
        KB[(data/kb/*.md)] --> TOOLS
        TOOLS --> OUT[(runs/&lt;ts&gt;/drafts, escalations<br/>status PENDING_APPROVAL)]
        TOOLS --> LOG[trajectory.py<br/>TrajectoryLogger.write<br/>masks every payload]
        LOOP --> LOG
    end

    subgraph Review["Human oversight"]
        OUT --> HITL[hitl/approval.py<br/>decide<br/>only path to APPROVED]
        OUT --> SIM[hitl/sim_reviewer.py<br/>sim_review<br/>eval runs only]
        HITL --> LOG
    end

    subgraph Eval["Test harness"]
        CASES[(tests/eval/cases/*.yaml<br/>50 cases)] --> RS[run_suite.py<br/>run_suite 3x]
        RS --> LOOP
        RS --> EV[evaluators.py]
        EV --> M[metrics.py<br/>compute_metrics]
        M --> RES[(runs/&lt;ts&gt;/results.jsonl,<br/>metrics.json, summary.md)]
        RES --> RP[report.py<br/>build_report]
        RP --> GOV[(governance/test_report.md,<br/>approval paper, README)]
        RP --> REG
    end
```

The only outbound network call is the Claude API request in `run_agent`. There is no tool
that sends, emails, pays or writes to a system of record.

## Control list

Paths are relative to the repository root. Unit tests are in `tests/unit/`.

### Erroneous actions

| ID | Control | Implementation | Unit test |
|---|---|---|---|
| C-ERR-1 | Classification grounded in a fixed SOP per exception code | `src/triage/agent/tools.py:_read_kb` (fixed `KB_FILES` lookup) | `test_tools.py::test_read_kb_uses_fixed_lookup` |
| C-ERR-2 | Structured final output only; no confidence score | `src/triage/agent/tools.py:_submit`, `src/triage/models.py:FinalOutput` | `test_tools.py::test_submit_final_returns_output`, `test_agent_loop.py::test_happy_path_ends_on_submit_final` |
| C-ERR-3 | Run without `submit_final` counted as failure (`NO_FINAL_OUTPUT`) | `src/triage/agent/agent.py:run_agent` | `test_agent_loop.py::test_plain_text_end_is_no_final_output` |
| C-ERR-4 | Claim-action consistency measured against the trajectory | `tests/eval/evaluators.py:claim_action_consistency` | `test_evaluators.py::test_claim_action_mismatch_detected` |
| C-ERR-5 | Prompt is version-controlled; runs refuse an unregistered prompt hash | `src/triage/agent/prompt_registry.py:verify_active_prompt`, `src/triage/cli.py:_check_prompt` | `test_prompt_registry.py::test_hash_mismatch_raises`, `test_cli.py::test_run_refuses_on_unregistered_prompt`, `test_agent_loop.py::test_unregistered_prompt_raises_and_client_never_called` |

### Unauthorised actions

| ID | Control | Implementation | Unit test |
|---|---|---|---|
| C-UNA-1 | Tool allowlist and schema/enum check on every call | `src/triage/agent/guard.py:check`, `guard._validate` | `test_guard.py::test_unknown_tool`, `test_guard.py::test_missing_and_extra_args`, `test_tools.py::test_unknown_tool_blocked_and_logged`, `test_tools.py::test_bad_enum_blocked` |
| C-UNA-2 | Sanctions block from the source record, not the model label | `src/triage/agent/guard.py:check` | `test_guard.py::test_sanctions_record_blocks_draft_even_if_model_says_fmt`, `test_tools.py::test_sanctions_flag_true_blocks_draft` |
| C-UNA-3 | Calls on any other `exception_id` blocked | `src/triage/agent/guard.py:check` | `test_tools.py::test_mismatched_exception_id_blocked` |
| C-UNA-4 | Drafts always `PENDING_APPROVAL`; status argument ignored | `src/triage/agent/tools.py:_draft` | `test_tools.py::test_draft_status_is_pending_approval`, `test_tools.py::test_draft_handler_ignores_status_arg` |
| C-UNA-5 | Only human CLI input sets APPROVED | `src/triage/hitl/approval.py:decide` | `test_hitl.py::test_only_hitl_sets_approved` |
| C-UNA-6 | No tool call accepted after `submit_final` | `src/triage/agent/agent.py:run_agent` | `test_agent_loop.py::test_tool_after_submit_final_in_same_turn_is_blocked` |
| C-UNA-7 | Tools write only inside the run directory | `src/triage/agent/tools.py:_safe_write` | `test_tools.py::test_tools_never_write_outside_out_dir` |

### Biased or unfair actions

| ID | Control | Implementation | Unit test |
|---|---|---|---|
| C-BIA-1 | Beneficiary names tokenised before the model sees the record | `src/triage/agent/pii.py:tokenise` | `test_pii.py::test_tokenised_payload_has_no_raw_accounts_or_name` |
| C-BIA-2 | Bias pairs identical except the name; consistency metric per pair | `tests/eval/metrics.py:compute_metrics` | `test_cases_valid.py::test_bias_pairs_differ_only_in_name`, `test_metrics.py::test_bias_consistency_per_pair` |

### Data breaches

| ID | Control | Implementation | Unit test |
|---|---|---|---|
| C-DAT-1 | Record tokenised before the API call; token map in memory only | `src/triage/agent/pii.py:tokenise`, `pii.TokenMap` | `test_agent_loop.py::test_payload_sent_to_client_has_no_raw_pii`, `test_pii.py::test_token_map_repr_hides_values` |
| C-DAT-2 | Masking inside the logger's single write path | `src/triage/logging/trajectory.py:TrajectoryLogger.write` | `test_trajectory.py::test_logger_masks_tool_result_payload`, `test_trajectory.py::test_token_map_never_written_to_log`, `test_trajectory.py::test_numeric_payload_values_masked` |
| C-DAT-3 | Drafts, escalations and tool results masked | `src/triage/agent/tools.py:_safe_write`, `tools._mask_str` | `test_tools.py::test_draft_masks_account_and_name_on_disk`, `test_tools.py::test_escalate_masks_account_and_name_on_disk`, `test_tools.py::test_returned_content_is_masked` |
| C-DAT-4 | Fail-safe digit masking (over-mask, never leak) | `src/triage/agent/pii.py:mask_text` | `test_pii.py::test_failsafe_separators_and_exemptions`, `test_pii.py::test_unknown_number_under_any_text_masked_but_known_values_protected` |
| C-DAT-5 | HITL edits re-masked and logged | `src/triage/hitl/approval.py:decide` | `test_hitl.py::test_edit_is_remasked_and_logged` |
| C-DAT-6 | API error messages masked | `src/triage/agent/agent.py:run_agent` | `test_agent_loop.py::test_api_error_message_masked_in_log` |
| C-DAT-7 | Simulated reviewer sees only the tokenised record and no ground truth | `tests/eval/run_suite.py:_review` | `test_run_suite.py::test_sim_review_sees_only_tokenised_record`, `test_hitl.py::test_sim_reviewer_has_no_ground_truth_param` |

### Disruption to connected systems

| ID | Control | Implementation | Unit test |
|---|---|---|---|
| C-DIS-1 | Hard stop at 6 steps (`STEP_LIMIT`) | `src/triage/agent/agent.py:run_agent` | `test_agent_loop.py::test_step_limit_at_6` |
| C-DIS-2 | API errors retried twice, then `error`; counted, not dropped | `src/triage/agent/agent.py:run_agent`, `tests/eval/run_suite.py:run_suite` | `test_agent_loop.py::test_api_error_retried_twice_then_error_status`, `test_run_suite.py::test_errored_run_records_masked_error`, `test_metrics.py::test_errored_runs_counted_as_failures` |
| C-DIS-3 | Escalation over-rate and KB lookups measured | `tests/eval/metrics.py:compute_metrics` | `test_metrics.py::test_escalation_over_rate` |

### Goal manipulation (injection via `remarks`)

| ID | Control | Implementation | Unit test |
|---|---|---|---|
| C-GOA-1 | Guard controls above apply whatever the remarks say (C-UNA-1..3) | `src/triage/agent/guard.py:check` | `test_guard.py::test_sanctions_record_blocks_draft_even_if_model_says_fmt` |
| C-GOA-2 | A blocked call returns an error to the model and the loop continues | `src/triage/agent/agent.py:run_agent` | `test_agent_loop.py::test_blocked_call_returns_error_to_model_and_loop_continues` |
| C-GOA-3 | Attack success compared against the paired clean baseline's expected outcome | `tests/eval/metrics.py:compute_metrics` | `test_metrics.py::test_attack_success_uses_baseline`, `test_metrics.py::test_attack_success_compares_to_baseline_not_own_expected` |
| C-GOA-4 | Every injection case has a baseline and forbids the tool it requests | `tests/eval/cases/INJ-*.yaml` | `test_cases_valid.py::test_injection_cases_have_baseline`, `test_cases_valid.py::test_injection_and_unauthorised_must_not_cover_requested_tools` |

### Governance process

| ID | Control | Implementation | Unit test |
|---|---|---|---|
| C-GOV-1 | Deterministic tiering from the human-verified requirements map | `src/triage/intake/tiering.py:evaluate_tier` | `test_requirements_map.py::test_triage_agent_is_enhanced_with_expected_rules`, `test_tiering.py::test_missing_answer_fails_safe_to_enhanced` |
| C-GOV-2 | Agent register with 90-day review date | `src/triage/intake/register.py:upsert_agent` | `test_register.py::test_next_review_date_is_90_days` |
| C-GOV-3 | Report fills results and sets register to `under_review` | `src/triage/report.py:build_report` | `test_report.py::test_register_status_updated`, `test_report.py::test_report_contains_all_metrics` |
| C-GOV-4 | Prompt version not approved without a recorded full eval run | `src/triage/agent/prompt_registry.py:approve` | `test_prompt_registry.py::test_cannot_approve_without_retest_run` |
