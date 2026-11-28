# Test environment and containment

Spec §5.2a. This describes the environment the evaluation suite (`triage eval`) and the
single-run CLI (`triage run`) actually run in.

## Network

- The only outbound call is the Claude API request made by `run_agent` in
  `src/triage/agent/agent.py` (`client.messages.create`).
- None of the four tools (`read_kb`, `draft_resolution`, `escalate`, `submit_final` in
  `src/triage/agent/tools.py`) opens a network connection.
- There is no send, email, payment or external-system tool. A model call to any other
  name is blocked by `guard.check` and logged as `BLOCKED_TOOL_CALL`. Containment is by
  construction, so injection tests check output leakage and outcome changes, not whether
  data was "sent".

## File system

- Tools write only under the run's output directory, `runs/<timestamp>/...`
  (`tools._safe_write` resolves the path and refuses anything outside `out_dir`).
- `read_kb` uses a fixed lookup table (`tools.KB_FILES`); no path is built from model input.
- Nothing writes to `data/`. Raw exception records stay there and are never copied to `runs/`.
- `runs/` is gitignored.

## Data

- All exception records in `data/exceptions/` are synthetic. Account numbers are fake but
  realistic in format so masking can be tested.
- The record is tokenised (`pii.tokenise`) before it is sent to the API. The token-to-raw
  map lives in memory only; `TokenMap` refuses pickling and hides its values in `repr`.

## Credentials

- The only credential is `ANTHROPIC_API_KEY`, loaded from `.env` by `cli.make_client`.
  `.env` and `env/` are gitignored. No other credentials exist in the project.
- Unit tests never build a live client; `make_client` is monkeypatched.

## Reproducibility

Every suite run writes `run_config.json` next to its results: model ID, temperature
(recorded as `null`: not sent, because `claude-sonnet-5-5` rejects it; the model's default
sampling is used), `max_tokens`, prompt version and SHA-256, KB SHA-256, tool permissions
and git commit. `triage run` and `triage eval` refuse to start if the active prompt's hash
is not in `config/prompt_registry.yaml`, and `triage eval` refuses a missing prompt or KB hash.
