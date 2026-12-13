# Агент уровня A: идёт к цели по шагам с явным состоянием, планом и перепланированием

import json
import sys
from datetime import datetime
from pathlib import Path

from llm_client import LLMError, chat
from parse_request import parse_request
from stats import load_listings
from tools import LOG_PATH, execute_tool
from validation import ValidationError

# Лимиты: агент обязан остановиться, когда любой из них достигнут
LIMITS = {
    "max_steps": 12,
    "max_tool_calls": 25,
    "max_replans": 2,
    "max_consecutive_failures": 3,
}

SEARCH_LIMIT = 10  # сколько кандидатов берём из поиска
BUDGET_STEP = 1.10
SUSPICIOUS_PCT = -40.0
TRACE_PATH = Path("logs/goal_trace.jsonl")

# Соседний район для перепланировfния
NEIGHBOURS = {
    "Bostandyk": "Almaly",
    "Almaly": "Bostandyk",
    "Medeu": "Bostandyk",
    "Auezov": "Almaly",
    "Alatau": "Auezov",
    "Nauryzbay": "Auezov",
    "Zhetysu": "Turksib",
    "Turksib": "Zhetysu",
}


def new_state(goal: str, top_n: int) -> dict:
    # Явное состояние агента: всё, что он знает и сделал, хранится здесь
    return {
        "goal": goal,
        "report": None,  # путь к сохранённому отчёту или почему не сохранён
        "top_n": top_n,
        "filters": None,
        "original_filters": None,
        "plan": [],
        "steps": 0,
        "tool_calls": 0,
        "replans": 0,
        "replan_notes": [],
        "found": [],
        "estimates": {},
        "ranked": [],
        "suspicious": [],
        "errors": [],
        "consecutive_failures": 0,
        "status": "running",
        "stop_reason": None,
        "trace": [],
    }


def record(state: dict, action: str, detail: dict, decision: str) -> None:
    # Одна запись в трассировку: что сделали, что увидели, что решили
    state["trace"].append(
        {
            "step": state["steps"],
            "action": action,
            "detail": detail,
            "decision": decision,
        }
    )


def stop(state: dict, status: str, reason: str) -> None:
    state["status"] = status
    state["stop_reason"] = reason
    state["plan"] = []


def call_tool(state: dict, name: str, args: dict, df, log_path, tool_fn) -> dict:
    # Все инструменты идут через диспетчер: права, проверка аргументов, журнал
    state["tool_calls"] += 1
    result = tool_fn(name, json.dumps(args), df, log_path)
    if "error" in result:
        state["errors"].append({"tool": name, "args": args, "error": result["error"]})
        state["consecutive_failures"] += 1
    else:
        state["consecutive_failures"] = 0
    return result


def replan(state: dict) -> None:
    # Поиск ничего не дал: сначала бюджет +10%, потом соседний район, не больше max_replans раз
    filters = state["filters"]
    if state["replans"] >= state["limits"]["max_replans"]:
        stop(state, "failed", f"Nothing found after {state['replans']} replans")
        return
    state["replans"] += 1
    if filters.get("max_price") is not None and state["replans"] == 1:
        old = filters["max_price"]
        filters["max_price"] = round(old * BUDGET_STEP)
        note = f"budget raised from {old:,} to {filters['max_price']:,} KZT"
    elif filters.get("district") in NEIGHBOURS:
        old = filters["district"]
        filters["district"] = NEIGHBOURS[old]
        note = f"district changed from {old} to {filters['district']}"
    else:
        stop(state, "failed", "Nothing found and there is nothing to relax")
        return
    state["replan_notes"].append(note)
    state["plan"] = ["search", "estimate", "rank", "verify"]  # новый план с начала
    record(state, "replan", {"replan": state["replans"]}, note)


def rank_undervalued(
    estimates: list[dict], top_n: int
) -> tuple[list[dict], list[dict]]:
    # Сортировка кодом, а не моделью: сначала самые дешёвые относительно справедливой цены
    normal = [e for e in estimates if e["deviation_pct"] > SUSPICIOUS_PCT]
    suspicious = [e for e in estimates if e["deviation_pct"] <= SUSPICIOUS_PCT]
    normal.sort(key=lambda e: e["deviation_pct"])  # от самого отрицательного
    return normal[:top_n], suspicious


def verify_result(state: dict) -> None:
    # Проверка перед словом "готово": каждая цифра в итоге должна совпадать с результатом инструмента
    found_prices = {item["id"]: item["price_kzt"] for item in state["found"]}
    for item in state["ranked"]:
        estimate = state["estimates"].get(item["listing_id"])
        if estimate is None or estimate["deviation_pct"] != item["deviation_pct"]:
            stop(
                state,
                "unverified",
                f"Result for {item['listing_id']} does not match the tool output",
            )
            return
        if found_prices.get(item["listing_id"]) != item["price_kzt"]:
            stop(
                state,
                "unverified",
                f"Price of {item['listing_id']} does not match the search result",
            )
            return

    if not state["ranked"]:
        stop(state, "failed", "No apartment could be ranked")
    elif state["replans"] > 0:
        stop(
            state,
            "partial",
            "Results use relaxed filters: " + "; ".join(state["replan_notes"]),
        )
    elif len(state["ranked"]) < state["top_n"]:
        stop(
            state,
            "partial",
            f"Only {len(state['ranked'])} of {state['top_n']} apartments found",
        )
    else:
        stop(state, "completed", "Goal reached")


def run_goal(
    goal: str,
    top_n: int = 5,
    chat_fn=chat,
    df=None,
    log_path=LOG_PATH,
    tool_fn=execute_tool,
    limits: dict | None = None,
    trace_path: Path | None = TRACE_PATH,
    save: bool = False,
    approve_fn=input,
) -> dict:
    # Главный цикл: план -> действие -> наблюдение -> обновление состояния -> продолжить / перепланировать / стоп
    state = new_state(goal, top_n)
    state["limits"] = {**LIMITS, **(limits or {})}

    if not 1 <= top_n <= SEARCH_LIMIT:
        stop(state, "failed", f"top_n must be from 1 to {SEARCH_LIMIT}")
        return finish(state, trace_path)

    # 1. Понять цель: единственное место, где работает модель
    try:
        parsed = parse_request(goal, chat_fn=chat_fn)
    except (LLMError, ValidationError) as error:
        stop(state, "failed", f"Could not understand the goal: {error}")
        return finish(state, trace_path)
    state["filters"] = dict(parsed["filters"])
    state["original_filters"] = dict(parsed["filters"])
    if all(value is None for value in state["filters"].values()):
        stop(state, "failed", "The goal has no search criteria")
        return finish(state, trace_path)

    # 2. План: найти -> оценить каждую -> отсортировать -> проверить
    state["plan"] = ["search", "estimate", "rank", "verify"]
    record(
        state,
        "plan",
        {"filters": state["filters"], "top_n": top_n},
        "plan: " + " -> ".join(state["plan"]),
    )

    if df is None:
        df = load_listings()

    # 3. Выполнение плана по шагам
    while state["status"] == "running":
        if not state["plan"]:
            stop(state, "failed", "Plan ended without a result")
            break
        if state["steps"] >= state["limits"]["max_steps"]:
            stop(
                state, "failed", f"Step limit reached ({state['limits']['max_steps']})"
            )
            break
        if state["tool_calls"] >= state["limits"]["max_tool_calls"]:
            stop(
                state,
                "failed",
                f"Tool call limit reached ({state['limits']['max_tool_calls']})",
            )
            break

        action = state["plan"].pop(0)
        state["steps"] += 1

        if action == "search":
            args = {
                key: value
                for key, value in state["filters"].items()
                if value is not None
            }
            args["limit"] = SEARCH_LIMIT
            result = call_tool(state, "search_listings", args, df, log_path, tool_fn)
            state["found"] = result.get("listings", [])
            if "error" in result:
                stop(state, "failed", f"Search failed: {result['error']}")
            elif not state["found"]:
                record(state, "search", args, "0 results -> replan")
                replan(state)
            else:
                record(
                    state,
                    "search",
                    args,
                    f"{len(state['found'])} results -> estimate each",
                )

        elif action == "estimate":
            state["estimates"] = {}
            for item in state["found"]:
                if state["tool_calls"] >= state["limits"]["max_tool_calls"]:
                    break  # лимит проверится в начале следующего шага
                result = call_tool(
                    state,
                    "estimate_price",
                    {"listing_id": item["id"]},
                    df,
                    log_path,
                    tool_fn,
                )
                if "error" not in result:
                    state["estimates"][item["id"]] = result
                if (
                    state["consecutive_failures"]
                    >= state["limits"]["max_consecutive_failures"]
                ):
                    stop(
                        state,
                        "failed",
                        f"Repeated tool failure: {state['errors'][-1]['error']}",
                    )
                    break
            record(
                state,
                "estimate",
                {"estimated": len(state["estimates"]), "errors": len(state["errors"])},
                (
                    "rank estimates"
                    if state["status"] == "running"
                    else state["stop_reason"]
                ),
            )

        elif action == "rank":
            state["ranked"], state["suspicious"] = rank_undervalued(
                list(state["estimates"].values()), top_n
            )
            record(
                state,
                "rank",
                {
                    "ranked": len(state["ranked"]),
                    "suspicious": len(state["suspicious"]),
                },
                "verify the result",
            )

        elif action == "verify":
            verify_result(state)
            record(state, "verify", {}, f"{state['status']}: {state['stop_reason']}")

    # 4. Сохранение отчёта: действие с последствиями, поэтому только после "yes" человека
    if save and state["status"] in ("completed", "partial"):
        save_report(state, df, log_path, approve_fn)

    return finish(state, trace_path)


def save_report(state: dict, df, log_path, approve_fn) -> None:
    # Спрашивает человека; без "yes" ничего не пишет; после записи проверяет файл
    filename = f"goal_{datetime.now():%Y%m%d_%H%M%S}.md"
    content = "# Apartment report\n\nGoal: " + state["goal"] + "\n\n```\n" + format_result(state) + "\n```\n"
    answer = approve_fn(f"Save report to reports/generated/{filename}? (yes/no): ")
    if str(answer).strip().lower() not in ("yes", "y", "да"):
        state["report"] = "not saved: the user did not approve"
        record(state, "save_report", {"filename": filename}, "user said no -> not saved")
        return

    # Право на запись даётся только здесь, на один вызов, после согласия человека
    result = execute_tool("save_report", {"filename": filename, "content": content}, df, log_path,
                          allowed={"read", "write"})
    if "error" in result:
        state["report"] = f"not saved: {result['error']}"
    else:
        # Проверка: файл существует и в нём есть каждая квартира из итога
        text = Path(result["saved"]).read_text(encoding="utf-8")
        missing = [item["listing_id"] for item in state["ranked"] if item["listing_id"] not in text]
        state["report"] = result["saved"] if not missing else f"saved but unverified, missing {missing}"
    record(state, "save_report", {"filename": filename}, state["report"])


def finish(state: dict, trace_path: Path | None) -> dict:
    # Сохраняем трассировку целиком: цель, шаги, решения, ошибки, причина остановки
    if trace_path is not None:
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        with open(trace_path, "a", encoding="utf-8") as f:
            entry = {
                key: state[key]
                for key in [
                    "goal",
                    "original_filters",
                    "filters",
                    "status",
                    "stop_reason",
                    "steps",
                    "tool_calls",
                    "replans",
                    "errors",
                    "trace",
                ]
            }
            entry["report"] = state.get("report")
            entry["time"] = datetime.now().isoformat(timespec="seconds")
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    return state


def format_result(state: dict) -> str:
    # Итог для пользователя: всё взято из состояния, модель тут не участвует
    lines = [
        f"Status: {state['status']} ({state['stop_reason']})",
        f"Filters: {state['filters']}",
        f"Steps: {state['steps']}, tool calls: {state['tool_calls']}, replans: {state['replans']}",
    ]
    if state["ranked"]:
        lines.append(f"\nMost undervalued (top {state['top_n']}):")
        for i, item in enumerate(state["ranked"], start=1):
            lines.append(
                f"{i}. {item['listing_id']}  {item['rooms']}-room {item['area_m2']} m2  "
                f"{item['price_kzt']:,} KZT, fair {item['fair_price_kzt']:,}  ({item['deviation_pct']:+.1f}%)"
            )
    if state["suspicious"]:
        lines.append("\nSuspiciously cheap, check the listing before trusting it:")
        for item in state["suspicious"]:
            lines.append(
                f"- {item['listing_id']}  {item['price_kzt']:,} KZT  ({item['deviation_pct']:+.1f}%)"
            )
    if state["errors"]:
        lines.append(f"\nTool errors: {len(state['errors'])}")
    if state.get("report"):
        lines.append(f"\nReport: {state['report']}")
    return "\n".join(lines)


# Этот блок работает только при прямом запуске файла, при import не работает
if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python src/goal_agent.py "your goal" [--top 5] [--save]')
        sys.exit(1)
    top = 5
    if "--top" in sys.argv:
        try:
            top = int(sys.argv[sys.argv.index("--top") + 1])
        except (IndexError, ValueError):
            print("--top needs a number from 1 to 10")
            sys.exit(1)
    print(format_result(run_goal(sys.argv[1], top_n=top, save="--save" in sys.argv)))