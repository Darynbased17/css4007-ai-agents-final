# Тесты уровня A: агент идёт к цели, перепланирует, ранжирует кодом, останавливается

import json

import pandas as pd

from goal_agent import run_goal, rank_undervalued
from tools import execute_tool


def fake_parser(filters):
    # Поддельная модель, которая переводит цель в заданные фильтры
    def reply(messages, **kwargs):
        return {"text": json.dumps(filters), "model": "fake", "input_tokens": 10, "output_tokens": 5}
    return reply


def table(prices, district="Bostandyk", rooms=2, area=50.0):
    # Квартиры одного района и одной комнатности, площадь у всех одинаковая
    rows = [{"id": 1000 + i, "district": district, "rooms": rooms, "area": area, "floor": 3, "floors_total": 9,
             "price": price, "address": "a", "url": f"u{i}"} for i, price in enumerate(prices)]
    df = pd.DataFrame(rows)
    df["price_per_m2"] = df["price"] / df["area"]
    df["rooms_group"] = df["rooms"].clip(upper=4)
    return df


MILLION = 1_000_000
# 8 двушек по 50 m2: медиана (46 + 48) / 2 = 47 млн, то есть 940 000 за m2
PRICES = [40 * MILLION, 42 * MILLION, 44 * MILLION, 46 * MILLION, 48 * MILLION, 50 * MILLION, 52 * MILLION, 54 * MILLION]
GOAL = {"district": "Bostandyk", "rooms": 2, "max_price": 45 * MILLION, "min_floor": None}


def run(filters, df, tmp_path, **kwargs):
    return run_goal("goal", chat_fn=fake_parser(filters), df=df, log_path=tmp_path / "log.jsonl",
                    trace_path=tmp_path / "trace.jsonl", **kwargs)


# 16. Полный путь к цели: найти, оценить, отсортировать кодом, проверить
def test_goal_completed_and_ranked_by_code(tmp_path):
    state = run(GOAL, table(PRICES), tmp_path, top_n=2)
    assert state["status"] == "completed"
    assert [item["price_kzt"] for item in state["ranked"]] == [40 * MILLION, 42 * MILLION]  # самая выгодная первой
    assert state["ranked"][0]["deviation_pct"] < state["ranked"][1]["deviation_pct"]
    assert (tmp_path / "trace.jsonl").exists()  # трассировка записана


# 17. Ничего не нашлось: бюджет +10%, второй поиск находит, итог честно помечен как partial
def test_replan_raises_budget(tmp_path):
    goal = dict(GOAL, max_price=39 * MILLION)  # дешевле 40 млн ничего нет, +10% это 42.9 млн
    state = run(goal, table(PRICES), tmp_path, top_n=2)
    assert state["replans"] == 1
    assert state["filters"]["max_price"] == 42_900_000
    assert state["status"] == "partial"
    assert "budget raised" in state["stop_reason"]


# 18. Перепланирование не бесконечно: после 2 попыток агент останавливается
def test_replanning_stops_after_limit(tmp_path):
    goal = dict(GOAL, max_price=10 * MILLION)
    state = run(goal, table(PRICES), tmp_path)
    assert state["replans"] == 2
    assert state["status"] == "failed"
    assert state["filters"]["district"] == "Almaly"  # второй раз сменили район на соседний


# 19. Подозрительно дешёвая квартира не попадает в лучшие, а показывается отдельно
def test_suspiciously_cheap_is_flagged():
    estimates = [{"listing_id": "1", "deviation_pct": -55.0}, {"listing_id": "2", "deviation_pct": -10.0},
                 {"listing_id": "3", "deviation_pct": -20.0}]
    ranked, suspicious = rank_undervalued(estimates, top_n=5)
    assert [item["listing_id"] for item in ranked] == ["3", "2"]
    assert [item["listing_id"] for item in suspicious] == ["1"]


# 20. Инструмент падает раз за разом: агент останавливается, а не крутится вечно
def test_repeated_tool_failure_stops_agent(tmp_path):
    calls = []

    def broken_estimate(name, arguments, df, log_path):
        calls.append(name)
        if name == "estimate_price":
            return {"error": "Tool failed unexpectedly: database is locked"}
        return execute_tool(name, arguments, df, log_path)

    state = run(GOAL, table(PRICES), tmp_path, tool_fn=broken_estimate)
    assert state["status"] == "failed"
    assert state["stop_reason"].startswith("Repeated tool failure")
    assert calls.count("estimate_price") == 3  # ровно 3 попытки подряд, потом стоп


# 21. Лимит шагов: агент останавливается и называет причину
def test_step_limit_stops_agent(tmp_path):
    state = run(GOAL, table(PRICES), tmp_path, limits={"max_steps": 2})
    assert state["status"] == "failed"
    assert "Step limit" in state["stop_reason"]
    assert state["steps"] == 2