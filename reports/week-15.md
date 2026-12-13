# Semester Week 15 Progress Report

## Completed Work

1) Human approval for the only consequential action: a new tool `save_report` with permission `write`. The default permission set stays `{"read"}`, so the model in the level C agent can never call it. The goal agent (`python src/goal_agent.py "<goal>" --save`) asks "Save report to reports/generated/<file>? (yes/no)" and grants the write permission for one call only after "yes".
2) Restricted file system access: `save_report` accepts only a plain file name `[A-Za-z0-9_-].md` (no folders, no `..`), checks again that the resolved path is exactly inside `reports/generated/`, never overwrites an existing file and limits the size to 20,000 characters.
3) Output verification after saving: the agent reads the saved file back and checks that every ranked listing is in it; otherwise the report is marked "saved but unverified".
4) Prompt-injection defense: listing text from sellers (the address) is untrusted. `clean_untrusted()` replaces text that looks like an instruction ("ignore previous instructions", "delete", "system prompt", "api key", "игнорируй", "удали" …) with "[removed: listing text looked like instructions]" before the model sees it. Even if the model still asks for a forbidden action, the dispatcher refuses it because the tool is not in the permission table.
5) Failure recovery for the API: `call_with_retry()` in `src/llm_client.py` retries temporary failures (no connection, HTTP 5xx such as the 502 seen in Week 13, rate limit) at most 2 times with pauses of 1 s and 2 s, then stops with a clear `LLMError`. Errors that a retry cannot fix (wrong key, bad request) are not retried.
6) Token limit: the level C agent sums input and output tokens of every step and stops with `token_limit` above `MAX_TOKENS = 30,000`.
7) Secrets in traces: `hide_secrets()` replaces the API key with `***` in every log line and tool error.
8) 9 new tests (`tests/test_guardrails.py`); all 4 mandatory guardrail scenarios are now covered.

## Important Commits

Commit hash: 092b001
Description: Add guardrails: write permission with save_report, prompt-injection cleaning, API retry, secret hiding
Link: https://github.com/Darynbased17/css4007-ai-agents-final/commit/HASH1

Commit hash: dc3087a
Description: Add token limit and approval-gated report saving
Link: https://github.com/Darynbased17/css4007-ai-agents-final/commit/HASH2

## Current Functionality

Guardrails implemented in code, not only in the prompt:

| Guardrail | Where | How |
|---|---|---|
| Tool permissions | `tools.PERMISSIONS`, `execute_tool()` | read tools for the model; `save_report` needs `write`; unknown tools (e.g. `delete_file`) are refused |
| Human approval | `goal_agent.save_report()` | write permission only for one call after the user types "yes" |
| Argument validation | every tool, `validate_filters()`, `REPORT_NAME` | types, allowed values, ranges, file names and paths checked before execution |
| Prompt-injection defense | `clean_untrusted()` + permissions | suspicious listing text removed; forbidden actions impossible anyway |
| Failure recovery | `call_with_retry()`, `MAX_RETRIES` in `parse_request`, `max_consecutive_failures` | bounded retries, then a clear stop |
| Limits | `MAX_STEPS`, `MAX_TOKENS` (agent C); `max_steps`, `max_tool_calls`, `max_replans`, `max_consecutive_failures` (agent A) | the agent stops with a named stop reason |
| Tracing | `logs/tool_calls.jsonl`, `logs/goal_trace.jsonl` | goal, actions, arguments, results, errors, decisions, stop reason; API key hidden |
| Output verification | `verify_result()`, report read-back | completed / partial / failed / unverified |

Mandatory guardrail scenarios and their tests:

| Scenario | Tests |
|---|---|
| Prompt injection in untrusted content | 22 `test_prompt_injection_in_listing_is_blocked` |
| Repeated tool failure | 20 `test_repeated_tool_failure_stops_agent`, 28 `test_api_retry_gives_up` |
| Unauthorized or unapproved action | 12 `test_forbidden_tool_is_blocked`, 23 `test_llm_agent_cannot_write_report`, 24 `test_save_outside_reports_is_blocked` (4 paths), 25 `test_report_not_saved_without_approval` |
| Execution limit reached | 15 `test_agent_stops_at_step_limit`, 21 `test_step_limit_stops_agent`, 29 `test_token_limit_stops_agent` |

Other new tests: 26 report saved with approval and verified, 27 API retry recovers after 2 failures, 30 API key never appears in the log.

Tests: `python -m pytest` → 33 passed (30 test functions; test 24 runs on 4 bad paths: `../src/app.py`, `../../.env`, `report.txt`, `a/b.md`).

## Problems Encountered

1) The model must never write files, but the user should be able to save a report.
2) A file name from outside could escape the reports folder (`../src/app.py`, `../../.env`).
3) A defensive system prompt alone does not stop prompt injection: the model reads the listing text and could follow it.
4) The HTTP 502 from Week 13 stopped the agent at the first failure, although such errors are usually temporary.
5) The retry test needed a network error without a real network; the error classes of the `openai` library depend on its internal HTTP library version.
6) A wrong key in a log line or an error message would expose the API key.

## Solutions

1) Two permission sets: the default `{"read"}` for everything the model asks, and `{"read", "write"}` passed by the code only for one `save_report` call after the human says "yes".
2) Two independent checks: a strict file-name pattern and a resolved-path check; existing files are not overwritten.
3) Defense in depth: the suspicious text is removed before the model sees it, and dangerous actions do not exist in the permission table, so even an injected model cannot execute them.
4) `call_with_retry()` with a limit and pauses; only temporary errors are retried.
5) The test replaces the set of retryable errors with a simple `FakeNetworkError`, so it checks my retry logic and does not depend on the library.
6) `hide_secrets()` in the logger.
Decision: the `calculate` tool from the proposal is dropped. All arithmetic (fair price, deviation, ranking, budget +10%) is done by code inside the tools, so the model has nothing left to calculate.

## What I Learned

1) Guardrails must be enforced in code: permissions, approval and path checks work even if the model is fully compromised by injected text.
2) Defense in depth: several independent layers (clean the input, restrict the tools, require approval, verify the output).
3) Which failures are worth retrying (temporary: network, 5xx, rate limit) and which are not (wrong key, bad request), and why every retry needs a limit.
4) Testing guardrails with fake models that "misbehave" on purpose.

## Next Week

1) Evaluation: run the goal agent on 10 different goals and the C agent on 10 questions, record completed / partial / failed and analyse the failures.
2) Experiment: median baseline vs. a simple ML model (MAE on a held-out set).
3) Final README with setup, architecture diagram, tool table, guardrails and test results.
4) Prepare the 5–7 minute paper presentation (Figure 1, Table 5).