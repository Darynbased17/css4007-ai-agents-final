# Semester Week 13 Progress Report

## Completed Work

1) Three read-only tools (`src/tools.py`): `search_listings` (apartments by district, rooms, maximum price, minimum floor, 1–10 results), `get_district_stats` (median price per m2 and number of listings for a district, optionally by rooms) and `estimate_price` (fair price of one listing = median price per m2 of the same district and room group × its area, with the asking price's deviation in %; if the group has fewer than 5 listings, the median of the whole district is used).
2) Tool permission policy: a `PERMISSIONS` table (all three tools are `read`) and `ALLOWED_PERMISSIONS = {"read"}`. A tool that is not in the table, for example `delete_file`, is never executed, even if the model asks for it.
3) Dispatcher `execute_tool()`: checks the permission, parses the JSON arguments from the model, validates them (unknown or missing arguments, district from the list of 8, rooms 1–6, limit 1–10, listing id only digits), runs the tool and never raises: any problem becomes `{"error": ...}` that is returned to the model. Every call is written to `logs/tool_calls.jsonl` (time, tool, arguments, ok, result).
4) Tool calling in the client (`chat_with_tools()` in `src/llm_client.py`): the tool descriptions (`TOOL_SCHEMAS`) are sent to the model, and the tool calls it requests are returned to the code.
5) Agent loop (`src/agent.py`): question → model → requested tools executed by code → results sent back to the model → … → final answer. The loop is limited to `MAX_STEPS = 6` model calls and reports a stop reason: `answered`, `max_steps`, `llm_error` or `invalid_request`.
6) 7 new tests (`tests/test_tools.py`), 15 tests in total.

## Important Commits

Commit hash: 2700789
Description: Add three read-only tools with permission table, argument checks and call log
Link: https://github.com/Darynbased17/css4007-ai-agents-final/commit/2700789

Commit hash: 52809b0
Description: Add tool-calling agent loop with step limit
Link: https://github.com/Darynbased17/css4007-ai-agents-final/commit/52809b0

## Current Functionality

`python src/agent.py "<question>"` with google/gemini-2.5-flash-lite:

| Question | Tools chosen by the model | Steps | Result |
|---|---|---|---|
| Найди 3 двушки в Бостандыкском до 45 млн и оцени, какая из них дешевле справедливой цены | search_listings, then estimate_price × 3 | 3 | 3 apartments, 37.3%, 33.3% and 28.3% below the fair price; the first one is the cheapest relative to its fair price |
| Что такое вторичка? | none | 1 | Answered from general knowledge, no data needed |
| Объявление 999999 дорогое? | estimate_price | 2 | Tool error "not found" → the agent honestly says the listing does not exist |
| Сколько стоит m2 однушки в Медеуском? | get_district_stats | 2 | The tool worked, but the second model call failed with HTTP 502 "Provider returned an empty response" → stop reason `llm_error`, no crash |

The multi-step answer was checked against the data: Bostandyk 2-room median is 976,562 KZT/m2; listing 3730460 (30,000,000 KZT, 49 m2) → fair price 47,851,563 → −37.3%; 3730879 (28,000,000, 43 m2) → −33.3%; 3734304 (35,000,000, 50 m2) → −28.3%. All three numbers match the tool results; the model did not invent any number.

Tests: `python -m pytest` → 15 passed.

| # | Test | What it proves |
|---|---|---|
| 9 | test_model_chooses_tool_and_gets_real_result | The requested tool is executed and its real result is sent back to the model; the call is logged |
| 10 | test_question_without_tools | A general question is answered with no tool calls |
| 11 | test_invalid_tool_arguments_are_rejected | `rooms: 99` is rejected before the tool runs; the log shows ok = false |
| 12 | test_forbidden_tool_is_blocked | `delete_file` is not in the permission table and is not executed |
| 13 | test_tool_error_is_given_to_model | A "not found" error is passed to the model instead of being hidden |
| 14 | test_estimate_price_falls_back_to_district | With fewer than 5 similar listings the district median is used |
| 15 | test_agent_stops_at_step_limit | A model that keeps asking for tools is stopped after exactly 6 calls |

## Problems Encountered

1) One run failed with HTTP 502 "Provider returned an empty response" on the second model call, after the tool had already returned its result, so the answer was lost.
2) In the multi-step example all three apartments are 28–37% below the fair price. This is not a coincidence: `search_listings` returns the cheapest per m2 first, so the results are selected from the bottom of the market (selection bias).
3) In the same example the model itself decided which apartment is the best deal. Ranking should be done by code, not by the model.
4) The third apartment (3734304) is on the first floor, because the question did not mention the floor.

## Solutions

1) The failure was handled as designed: `LLMError` → stop reason `llm_error`, a clear message, no crash. Running the same question again worked. Retrying API failures with a pause and a limit is planned as a Week 15 guardrail.
2) and 3) For the Week 14 agent: the ranking by deviation will be computed in code (`rank_undervalued`), and an apartment far below the median (for example 3731434 in Medeu: −53.2%) will be marked "suspiciously cheap, check the listing".
4) Not a bug: the agent follows the request. The user can add "не первый этаж".

## What I Learned

1) How tool calling works: the model only sees the tool descriptions (name, purpose, arguments) and returns a request to call a tool; the code executes it and sends the result back as a `tool` message.
2) The model can request several tools in one step (three `estimate_price` calls at once), so 4 tool calls took only 3 steps.
3) Permissions must be enforced in code (the dispatcher), not only in the prompt: the model can ask for anything.
4) A tool should return errors as data, so the model can explain them honestly instead of inventing an answer.
5) External APIs fail (HTTP 502); the program must stop cleanly and say why.

## Next Week

1) Multi-step agent with explicit state (goal, plan, found listings, estimates, steps, tool calls, errors, status, stop reason) and planning.
2) `rank_undervalued` in code, and a "suspiciously cheap" flag.
3) Replanning when a search finds nothing: budget +10% or a neighbouring district, at most 2 times.
4) `calculate` (safe arithmetic with `ast`) and `save_report` (write only to `reports/`, only after the user says yes).
5) Stopping conditions: goal completed, limits reached, repeated failure.
6) Carried over: a harder request set for the model experiment (decimal millions, ranges, places that are not districts, a prompt-injection attempt).
7) Research paper selection (`reports/paper-selection.md`).
8) Ask the instructor: is the topic accepted for level A, can I use my own scraped CSV snapshot, can I write my own agent loop without LangGraph.