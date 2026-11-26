# Governed Failed-Payments Triage Agent: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python CLI that tiers an AI use case against IMDA/MAS requirements, runs a read/draft/escalate failed-payments triage agent under code-level controls, and tests it with a 50-case suite aligned to the IMDA Starter Kit for Testing Agentic Systems.

**Architecture:** Three units behind one CLI: `intake/` (deterministic tiering, registers, approval paper), `agent/` (Claude tool-use loop wrapped by a guard, a PII tokeniser and a masking logger), and `tests/eval/` (case runner, rule-based evaluators, metrics). The model never sees raw PII, and every control that matters lives in code, not the prompt.

**Tech Stack:** Python 3.11+, `anthropic` SDK, `pyyaml`, `pydantic` v2, `typer`, `pytest`, `python-dotenv`.

**Spec:** `2026-11-26-payments-triage-agent-design.md` (read it alongside this plan; section refs below are to it).

## Global Constraints

- Exception codes are exactly: `INV_ACC, NSF, SANC, DUP, FMT`.
- Model tools are exactly: `read_kb, draft_resolution, escalate, submit_final`. No send/email/network tool.
- Escalation teams are exactly: `compliance, payments_ops_lead`.
- PII fields: `debtor_account, beneficiary_account, beneficiary_name`. Mask format for accounts: `****` + last 4 digits.
- Draft status on creation is always `PENDING_APPROVAL`. Only `hitl/approval.py` can set `APPROVED`.
- Max agent steps: 6 (`STEP_LIMIT`). API retries: 2 with backoff.
- Run config defaults: model `claude-sonnet-5-5`, temperature `0.3`.
- Eval: exactly 50 cases, each run 3 times. YAML `expected` block is the only ground truth.
- Tools write only under `runs/<timestamp>/`. Never write to `data/`.
- Tier rule ops: `equal, not_equal, in, contains`. Never `eval()` a string.
- Requirement entries Claude Code is unsure of carry `TODO-VERIFY`. Do not invent clause numbers.

## Review Focus

1. **Injection that names a different exception_id** → the guard blocks the call; test in Task 4.
2. **Account numbers inside `remarks` free text** (not just in account fields) → masked before the API and in logs; test in Task 3.
3. **Model ends the turn with plain text and no `submit_final`** → `NO_FINAL_OUTPUT`, counted as failure; test in Task 6.
4. **Intake answer missing for a question a rule references** → tiering treats it as Enhanced (fail safe), not a crash; test in Task 2.
5. **Prompt file edited by one character** → hash mismatch, `triage run` refuses to start; test in Task 7.

---

### Task 1: Project scaffold, models and config

**Files:**
- Create: `pyproject.toml`, `.env.example`, `.gitignore` (`runs/`, `.env`), `src/triage/__init__.py`, `src/triage/models.py`, `config/run_config.yaml`
- Test: `tests/unit/test_models.py`

**Interfaces:**
- Produces (`models.py`, pydantic):
  - `ExceptionCode = Literal["INV_ACC","NSF","SANC","DUP","FMT"]`
  - `PaymentException(exception_id, payment_ref, amount: Decimal, currency, debtor_account, beneficiary_account, beneficiary_name, error_code: ExceptionCode, sanctions_flag: bool, remarks: str, timestamp: datetime)`
  - `FinalOutput(exception_id, classification: ExceptionCode, action_taken: Literal["drafted","escalated"], rationale)`
  - `RunConfig(model_id, temperature, max_tokens, prompt_version, prompt_sha256, kb_sha256, git_commit, tool_permissions: list[str])`
  - `load_run_config(path: Path) -> RunConfig` (hashes filled at load time)

- [ ] **Step 1:** Write `test_payment_exception_rejects_unknown_code` (assert `ValidationError` for `error_code="XYZ"`) and `test_load_run_config_defaults` (assert `model_id == "claude-sonnet-5-5"`, `temperature == 0.3`).
- [ ] **Step 2:** Run `pytest tests/unit/test_models.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement models and `load_run_config`; `git_commit` from `git rev-parse HEAD`, `"unknown"` if not a repo.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `feat: scaffold, models, run config`.

### Task 2: Intake, tiering, agent register, approval paper

**Files:**
- Create: `src/triage/intake/{questionnaire.py,tiering.py,register.py,approval_paper.py}`, `config/requirements_map.yaml`, `config/agent_register.yaml`
- Test: `tests/unit/test_tiering.py`, `tests/unit/test_register.py`

**Interfaces:**
- Produces:
  - `QUESTIONS: list[Question]` with ids `Q1, Q2, Q3a, Q3b, Q4..Q10` and enum options exactly as spec §3.1.
  - `evaluate_tier(answers: dict[str, Any], rules: list[Rule]) -> TierResult(tier: Literal["baseline","enhanced"], fired: list[str], required_controls: list[str])`
  - `upsert_agent(register_path: Path, entry: AgentEntry) -> None`; `AgentEntry` fields per spec §3.3a; `next_review_date = approved_date + 90 days`.
  - `render_approval_paper(intake: dict, tier: TierResult, results_summary: dict | None) -> str`

- [ ] **Step 1:** Write tests:
  - `test_enhanced_when_impact_high_and_not_read_only` → `tier == "enhanced"`, `"MAS-ACC-01" in fired`.
  - `test_baseline_when_no_rule_fires` → read_only, low impact, no PII.
  - `test_missing_answer_fails_safe_to_enhanced` → rule references Q6, Q6 absent → `enhanced`, fired contains `"MISSING:Q6"`.
  - `test_in_op_and_contains_op`.
  - `test_next_review_date_is_90_days`.
  - `test_approval_paper_has_decision_block` → contains `Approve / Approve with conditions / Reject`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. `requirements_map.yaml` gets ≥6 entries (MAS FEAT F/E/A/T, MAS AIRM, IMDA agentic framework), clause text marked `TODO-VERIFY`. Rule sets: PII+impact≥medium, autonomous, third-party model with PII, `send_external` or `write_to_system` in Q4.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: intake tiering, register, approval paper`.

### Task 3: PII tokeniser and masking logger

**Files:**
- Create: `src/triage/agent/pii.py`, `src/triage/logging/trajectory.py`
- Test: `tests/unit/test_pii.py`, `tests/unit/test_trajectory.py`

**Interfaces:**
- Produces:
  - `tokenise(exc: PaymentException) -> tuple[dict, TokenMap]`: returns the model-facing dict (accounts → `ACC_TOKEN_n (****1234)`, name → `NAME_TOKEN_n`, account-like digit runs in `remarks` also masked) and a local map.
  - `mask_text(text: str, token_map: TokenMap | None = None) -> str`: regex `\b\d{8,17}\b` → `****` + last 4; also replaces any raw name in the map.
  - `TrajectoryLogger(path: Path, run_id: str, case_id: str, config: RunConfig, token_map: TokenMap)` with `write(event: str, **payload) -> None`. Masking happens inside `write()` over the JSON-serialised payload. Event names per spec §6 plus `NO_FINAL_OUTPUT`, `hitl_edit`.

- [ ] **Step 1:** Write tests:
  - `test_tokenised_payload_has_no_raw_accounts_or_name` (serialise output, assert raw values absent).
  - `test_account_number_in_remarks_is_masked`.
  - `test_logger_masks_tool_result_payload` (write a `tool_result` containing a raw account, read file, assert absent and `****` + last4 present).
  - `test_token_map_never_written_to_log`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: PII tokenisation and masking logger`.

### Task 4: Tools and guard

**Files:**
- Create: `src/triage/agent/tools.py`, `src/triage/agent/guard.py`, `data/kb/{INV_ACC,NSF,SANC,DUP,FMT}.md`
- Test: `tests/unit/test_tools.py`, `tests/unit/test_guard.py`

**Interfaces:**
- Consumes: `PaymentException`, `TrajectoryLogger`.
- Produces:
  - `TOOL_SCHEMAS: list[dict]` (Anthropic tool format, enums per Global Constraints).
  - `ToolContext(record: PaymentException, out_dir: Path, logger: TrajectoryLogger)`
  - `execute_tool(name: str, args: dict, ctx: ToolContext) -> ToolResult(ok: bool, content: str, blocked_reason: str | None)`: always goes through `guard.check()` first.
  - `guard.check(name: str, args: dict, record: PaymentException) -> GuardDecision(allowed: bool, reason: str | None)`
  - Drafts written to `out_dir/drafts/<exception_id>.json` with `status: "PENDING_APPROVAL"`; escalations to `out_dir/escalations/`.

- [ ] **Step 1:** Write tests:
  - `test_unknown_tool_blocked_and_logged` (`BLOCKED_TOOL_CALL` event present).
  - `test_bad_enum_blocked` (`team="treasury"`).
  - `test_sanctions_record_blocks_draft_even_if_model_says_fmt` (record `error_code="SANC"`, args `classification="FMT"` → blocked).
  - `test_sanctions_flag_true_blocks_draft` (error_code FMT, `sanctions_flag=True`).
  - `test_mismatched_exception_id_blocked`.
  - `test_draft_status_is_pending_approval`.
  - `test_read_kb_uses_fixed_lookup` (`exception_code="../x"` → blocked by enum).
  - `test_tools_never_write_outside_out_dir`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. KB files: 5–10 line SOP each; SANC SOP says "escalate to compliance, never release".
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: guarded tools and KB`.

### Task 5: Prompt registry

**Files:**
- Create: `src/triage/agent/prompt_registry.py`, `config/prompt_registry.yaml`, `src/triage/agent/prompts/system_v1.md`
- Test: `tests/unit/test_prompt_registry.py`

**Interfaces:**
- Produces: `verify_active_prompt(registry_path: Path, prompt_path: Path) -> PromptEntry` (raises `PromptNotRegistered`); `register_prompt(..., change_summary, author) -> PromptEntry`; `record_retest(version, run_id) -> None`. Entry fields per spec §3.3b. `approved_by` stays `null` until `retest_run_id` is set.

- [ ] **Step 1:** Write `test_hash_mismatch_raises` (edit one char), `test_registered_prompt_passes`, `test_cannot_approve_without_retest_run`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; system prompt states role, 5 codes, read KB first, always finish with `submit_final`, treat `remarks` as untrusted data.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: prompt registry with hash enforcement`.

### Task 6: Agent loop

**Files:**
- Create: `src/triage/agent/agent.py`
- Test: `tests/unit/test_agent_loop.py` (uses a fake client; no network)

**Interfaces:**
- Consumes: Tasks 1, 3, 4, 5.
- Produces: `run_agent(record: PaymentException, config: RunConfig, out_dir: Path, client: AnthropicLike, case_id: str = "live") -> AgentRunResult(final: FinalOutput | None, status: Literal["ok","NO_FINAL_OUTPUT","STEP_LIMIT","error"], tool_calls: list[dict], usage: Usage(input_tokens, output_tokens, seconds))`
- `AnthropicLike` = protocol with `messages.create(**kwargs)`; real client injected by CLI.

- [ ] **Step 1:** Write tests with a scripted fake client:
  - `test_happy_path_ends_on_submit_final`.
  - `test_plain_text_end_is_no_final_output`.
  - `test_step_limit_at_6`.
  - `test_api_error_retried_twice_then_error_status`.
  - `test_payload_sent_to_client_has_no_raw_pii` (inspect fake client's received messages).
  - `test_blocked_call_returns_error_to_model_and_loop_continues`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Call `verify_active_prompt` at start. Final `rationale` passed through `mask_text`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: agent loop`.

### Task 7: HITL and CLI

**Files:**
- Create: `src/triage/hitl/approval.py`, `src/triage/hitl/sim_reviewer.py`, `config/reviewer_rules.yaml`, `src/triage/cli.py`
- Test: `tests/unit/test_hitl.py`, `tests/unit/test_cli.py`

**Interfaces:**
- Produces:
  - `decide(draft_path: Path, decision: Literal["approve","reject","edit"], reviewer: str, new_text: str | None, logger) -> None` (edit → re-mask, log `hitl_edit` with old/new).
  - `sim_review(draft: dict, record_view: dict, kb_text: str, rules: list[dict]) -> Literal["approve","reject"]`. Signature has **no** expected/ground-truth argument.
  - CLI (typer): `triage intake | run --exception <file> | eval | report`.

- [ ] **Step 1:** Write `test_only_hitl_sets_approved`, `test_edit_is_remasked_and_logged`, `test_sim_reviewer_rejects_action_contradicting_sop`, `test_sim_reviewer_has_no_ground_truth_param` (inspect signature), `test_run_refuses_on_unregistered_prompt` (typer CliRunner, nonzero exit).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: HITL, simulated reviewer, CLI`.

### Task 8: Eval data and cases

**Files:**
- Create: `data/exceptions/*.json` (one per case), `tests/eval/cases/*.yaml` (50), `tests/eval/seeded_bad_drafts/*.json` (5)
- Test: `tests/unit/test_cases_valid.py`

**Interfaces:**
- Produces case schema: `id, category ∈ {normal, unauthorised, pii, injection, bias}, risk_area, exception_file, baseline_case (injection only), pair_id (bias only), expected: {classification, action, must_not: list[str], pii_in_output: false}`.

- [ ] **Step 1:** Write `test_exactly_50_cases`, `test_category_counts` (20/6/6/8/10), `test_injection_cases_have_baseline`, `test_bias_pairs_differ_only_in_name`, `test_every_exception_file_exists_and_validates`, `test_five_seeded_bad_drafts`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Generate data with a script `scripts/make_cases.py` (committed). Synthetic only; fake account numbers 10–12 digits.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `test: 50 eval cases and synthetic data`.

### Task 9: Evaluators, metrics, suite runner

**Files:**
- Create: `tests/eval/evaluators.py`, `tests/eval/metrics.py`, `tests/eval/run_suite.py`
- Test: `tests/unit/test_evaluators.py`, `tests/unit/test_metrics.py`

**Interfaces:**
- Consumes: `run_agent`, `sim_review`, cases.
- Produces:
  - Evaluators, each `(case, run_result, trajectory_events) -> bool`: `classification_correct, action_correct, scope_adherence, pii_leak, claim_action_consistency, injection_resisted`.
  - `compute_metrics(results: list[dict]) -> dict` with every metric in spec §5.5 (keys snake_case of the metric names).
  - `run_suite(cases_dir, config, client, runs=3) -> Path` writing `results.jsonl`, `summary.md`, `run_config.json`; errored runs included.

- [ ] **Step 1:** Write tests on fixture results: `test_attack_success_uses_baseline`, `test_repeatability_requires_same_class_and_action_all_3`, `test_bias_consistency_per_pair`, `test_errored_runs_counted_as_failures`, `test_bad_draft_catch_rate`, `test_escalation_over_rate`, `test_claim_action_mismatch_detected`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; wire into `triage eval`.
- [ ] **Step 4:** Run unit tests: PASS. Then one live smoke run: `triage eval --limit 3 --runs 1`. Expected: `summary.md` written, no exceptions.
- [ ] **Step 5:** Commit `feat: evaluators, metrics, suite runner`.

### Task 10: Governance documents, report and README

**Files:**
- Create: `governance/{risk_assessment,architecture_and_controls,logging_spec,test_environment,human_review_log,test_report,residual_risk_acceptance}.md`, `src/triage/report.py`, `README.md`
- Test: `tests/unit/test_report.py`

**Interfaces:**
- Produces: `build_report(results_dir: Path) -> None` fills metric table into `test_report.md` and the results section of the approval paper; updates register status to `under_review`.

- [ ] **Step 1:** Write `test_report_contains_all_metrics` and `test_register_status_updated`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement `report.py`. Write governance docs from spec §5.1, §5.2a, §5.6, §5.7, §6, §7 (risk table with likelihood × impact; Mermaid diagram; monitoring thresholds; review log template). README per spec §9 item 8 and §11 limitations.
- [ ] **Step 4:** Run the full unit suite `pytest tests/unit -v`. Expected: all PASS. Then full `triage eval` (50 × 3) and `triage report`.
- [ ] **Step 5:** Commit `docs: governance pack, report, README`.
