# Semester Week 14 Progress Report

## Completed Work

1) A-level goal agent (`src/goal_agent.py`): `run_goal()` works towards a goal such as "find the most undervalued 2-room apartments in Bostandyk up to 45M" in explicit steps. The LLM is used only to understand the goal (text → validated filters through `parse_request`); the plan and every decision are made by code, and all tools are called through the same `execute_tool()` dispatcher (permissions, argument checks, call log).
2) Explicit state: one `state` dictionary holds the goal, `top_n`, current and original filters, the remaining plan, steps, tool calls, replans and their reasons, found listings, estimates, ranked and suspicious results, errors, consecutive failures, status, stop reason and the trace.
3) Planning and conditional decisions: plan `search → estimate → rank → verify`. After every step the agent observes the result and decides to continue, replan or stop. Replanning when a search finds nothing: first the budget +10%, then a neighbouring district (`NEIGHBOURS` table), at most 2 replans.
4) Ranking in code: `rank_undervalued()` sorts by deviation from the fair price. Apartments more than 40% below the fair price are not treated as bargains but listed separately as "suspiciously cheap, check the listing".
5) Result verification: `verify_result()` checks that every ranked deviation and price matches the tool output before reporting success; statuses `completed`, `partial` (relaxed filters or fewer results than asked), `failed`, `unverified`.
6) Stopping conditions and limits: goal reached, `max_steps = 12`, `max_tool_calls = 25`, `max_replans = 2`, 3 consecutive tool failures. The whole run (goal, filters, steps, decisions, errors, stop reason) is appended to `logs/goal_trace.jsonl`.
7) 6 new tests (`tests/test_goal_agent.py`), 21 tests in total.
8) Research paper selection (`reports/paper-selection.md`) and the hard request experiment carried over from Weeks 12–13 (`python experiments/compare_models.py --hard`).

## Important Commits

Commit hash: 9428bc6
Description: Add goal agent with explicit state, planning, replanning and stopping conditions
Link: https://github.com/Darynbased17/css4007-ai-agents-final/commit/9428bc6

Commit hash: 76698ef
Description: Add research paper selection and hard request experiment
Link: https://github.com/Darynbased17/css4007-ai-agents-final/commit/76698ef

## Current Functionality

`python src/goal_agent.py "<goal>" --top N` with google/gemini-2.5-flash-lite:

| Goal | Status | Steps / tool calls / replans | Result |
|---|---|---|---|
| двушки в Бостандыкском до 45 млн, top 5 | completed | 4 / 11 / 0 | 5 apartments from −37.3% to −27.8% below the fair price |
| однушки в Медеуском до 30 млн, top 5 | completed | 4 / 11 / 0 | 5 apartments from −34.3% to −17.3%; 2 listings flagged as suspiciously cheap (−53.2%, −43.4%) |
| трёшка в Бостандыкском до 37 млн, top 3 | partial | 5 / 3 / 1 | nothing under 37M → budget raised to 40.7M → 1 apartment (−28.2%) |
| трёшка в Бостандыкском до 35 млн, top 3 | partial | 6 / 5 / 2 | budget +10% not enough → district changed to Almaly → 2 apartments (−26.7%, −20.3%) |
| трёшка в Медеуском до 15 млн, top 3 | failed | 3 / 3 / 2 | nothing after budget +10% and a neighbouring district → honest stop "Nothing found after 2 replans" |

Hard request experiment (10 new labelled requests: decimal millions, a price written in words, price and room ranges, "в центре", a landmark instead of a district, "этаж не выше 5", billions, a prompt-injection attempt), now with validation and retries:

| Model | Correct | Errors | Retries | Tokens in / out | Avg latency | Cost of 10 requests |
|---|---|---|---|---|---|---|
| openai/gpt-oss-20b | 10/10 | 0 | 0 | 4,830 / 2,392 | 3.29 s | $0.000504 |
| google/gemini-2.5-flash-lite | 9/10 | 0 | 0 | 4,137 / 333 | 1.23 s | $0.000547 |

Tests: `python -m pytest` → 21 passed. New tests:

| # | Test | What it proves |
|---|---|---|
| 16 | test_goal_completed_and_ranked_by_code | Full path to the goal; the best deal comes first; the trace is written |
| 17 | test_replan_raises_budget | 0 results → budget +10% → found → status partial with the reason |
| 18 | test_replanning_stops_after_limit | After 2 replans (budget, then neighbour district) the agent stops with failed |
| 19 | test_suspiciously_cheap_is_flagged | A listing 55% below the fair price is separated from the ranking |
| 20 | test_repeated_tool_failure_stops_agent | A tool failing 3 times in a row stops the agent (guardrail test: repeated tool failure) |
| 21 | test_step_limit_stops_agent | The agent stops at the step limit with a stop reason (guardrail test: limit reached) |

Paper selected: "Do LLM Agents Execute the Plans They Declare? From Planning-Mode Declaration to Pattern-Specific Execution" (Oota et al., arXiv 2609.38108, 29 September 2026).

## Problems Encountered

1) The first hard experiment finally separated the models: gemini-2.5-flash-lite turned "однушка в центре" into `Almaly` instead of `null`. Almaly is in fact the historical centre of Almaty, so the model used its own knowledge of the city instead of the prompt rule "a place that is not a district → null".
2) This wrong answer passed validation, because `Almaly` is a valid district. Code validation catches format errors (a Russian district name, `"rooms": "two"`), but not errors of meaning.
3) gpt-oss-20b was correct on 10/10 but 2.7 times slower (3.29 s vs 1.23 s) and produced 7 times more output tokens because of its reasoning.
4) A plan written only as text for the model is not reliable: the selected paper reports that Plan+ReAct agents keep their declared plan in only 22–45% of runs.
5) Running the tests from the `tests` folder with another project's virtual environment failed with "No module named pytest".
6) Number of steps does not count replans as steps: the failed example shows 3 steps but 2 replans in between.

## Solutions

1) and 2) Recorded as a known limitation. Options for the next weeks: an explicit prompt rule for "центр", or asking the user to choose a district; the semantic accuracy is measured by the labelled experiment, not by validation.
3) Kept gemini-2.5-flash-lite as the main model: the only error is a debatable one, and the goal agent calls the model once per goal, while the level C agent calls it many times, where speed matters.
4) The plan is executed by code (Sequential pattern in the paper's terms): the model only understands the goal, and the code runs the plan, revises it after an observation and verifies the result. The paper's results (ALFWorld success 0.48 → 0.92 when the plan is enforced by an executor) support this design.
5) Always run commands from the repository root with the project's Python: `python -m pytest`, `python src/goal_agent.py ...`.
6) Documented: `steps` counts executed plan actions; `replans` is reported separately in the state and the trace.

Decisions confirmed with the instructor this week: the apartment topic is accepted for level A, and using my own scraped CSV snapshot is allowed. LangGraph is not required, so I keep my own Python agent loop, which I can explain line by line.

## What I Learned

1) The difference between a level C agent (the model chooses tools in a loop) and a level A agent (explicit state, a plan, observation after every step, replanning, limits, stopping conditions, verification).
2) Keeping all agent knowledge in one explicit state makes every decision visible, testable and traceable.
3) Replanning must be bounded and honest: relaxed filters lead to `partial`, not `completed`.
4) Validation checks form, not meaning; semantic errors need labelled tests.
5) How to read a research paper's abstract, method, experiments and limitations, and connect them to my own design.
6) A harder labelled test set is needed to see differences between models.

## Next Week

1) `save_report` (write only to `reports/`, only after the user answers yes) and `calculate` (safe arithmetic with `ast`).
2) Guardrails: prompt-injection defense for listing text, retry with a pause for API failures (the HTTP 502 case), token limit.
3) Tests for unauthorized actions: writing outside `reports/`, saving without approval, a prompt-injection listing.
4) Full trace for every run, without secrets.
5) Prompt rule or user question for places that are not districts ("в центре").