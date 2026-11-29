# Тесты уровня C: инструменты, права, проверка аргументов, цикл агента

import json

import pandas as pd

from agent import MAX_STEPS, run_agent
from tools import execute_tool


def small_table():
    # 6 квартир: в Medeu 5 однушек, в Turksib одна двушка
    rows = [
        {
            "id": 100 + i,
            "district": "Medeu",
            "rooms": 1,
            "area": 40.0,
            "floor": 3,
            "floors_total": 9,
            "price": 30_000_000 + i * 1_000_000,
            "address": "a",
            "url": f"u{i}",
        }
        for i in range(5)
    ]
    rows.append(
        {
            "id": 200,
            "district": "Turksib",
            "rooms": 2,
            "area": 50.0,
            "floor": 2,
            "floors_total": 5,
            "price": 25_000_000,
            "address": "b",
            "url": "t",
        }
    )
    df = pd.DataFrame(rows)
    df["price_per_m2"] = df["price"] / df["area"]
    df["rooms_group"] = df["rooms"].clip(upper=4)
    return df


class FakeToolLLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def __call__(self, messages, **kwargs):
        self.seen.append([dict(m) for m in messages])
        return self.replies.pop(0)


def tool_call(name, arguments, call_id="call_1"):
    return {
        "content": "",
        "tool_calls": [
            {"id": call_id, "name": name, "arguments": json.dumps(arguments)}
        ],
        "input_tokens": 10,
        "output_tokens": 5,
    }


def final(text):
    return {"content": text, "tool_calls": [], "input_tokens": 10, "output_tokens": 5}


def read_log(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# 9. Модель выбирает инструмент, код его выполняет, результат уходит обратно модели
def test_model_chooses_tool_and_gets_real_result(tmp_path):
    log = tmp_path / "log.jsonl"
    fake = FakeToolLLM(
        [
            tool_call("get_district_stats", {"district": "Medeu", "rooms": 1}),
            final("Median is 800,000"),
        ]
    )
    outcome = run_agent(
        "Сколько стоит m2 однушки в Медеуском?",
        chat_fn=fake,
        df=small_table(),
        log_path=log,
    )
    assert outcome["tool_calls"] == ["get_district_stats"]
    assert outcome["stop_reason"] == "answered"
    tool_message = fake.seen[1][-1]  # последнее сообщение перед вторым вызовом модели
    assert tool_message["role"] == "tool"
    assert (
        json.loads(tool_message["content"])["median_price_per_m2_kzt"] == 800000
    )  # медиана 5 однушек
    assert read_log(log)[0]["ok"] is True


# 10. Вопрос без данных: модель отвечает сама, ни одного инструмента
def test_question_without_tools(tmp_path):
    fake = FakeToolLLM(
        [final("A resale apartment is one that has already had an owner")]
    )
    outcome = run_agent(
        "Что такое вторичка?",
        chat_fn=fake,
        df=small_table(),
        log_path=tmp_path / "log.jsonl",
    )
    assert outcome["tool_calls"] == []
    assert outcome["steps"] == 1


# 11. Неверные аргументы отклоняются до выполнения
def test_invalid_tool_arguments_are_rejected(tmp_path):
    log = tmp_path / "log.jsonl"
    result = execute_tool(
        "search_listings", '{"district": "Medeu", "rooms": 99}', small_table(), log
    )
    assert "error" in result and "rooms" in result["error"]
    assert read_log(log)[0]["ok"] is False


# 12. Права: инструмент, которого нет в таблице прав, не выполняется, даже если модель просит
def test_forbidden_tool_is_blocked(tmp_path):
    result = execute_tool(
        "delete_file",
        '{"path": "data/listings.csv"}',
        small_table(),
        tmp_path / "log.jsonl",
    )
    assert result == {"error": "Tool 'delete_file' is not allowed"}


# 13. Ошибка инструмента возвращается модели, а не скрывается
def test_tool_error_is_given_to_model(tmp_path):
    fake = FakeToolLLM(
        [
            tool_call("estimate_price", {"listing_id": "999999"}),
            final("This listing was not found"),
        ]
    )
    run_agent(
        "Объявление 999999 дорогое?",
        chat_fn=fake,
        df=small_table(),
        log_path=tmp_path / "log.jsonl",
    )
    tool_message = fake.seen[1][-1]
    assert "not found" in json.loads(tool_message["content"])["error"]


# 14. Мало похожих квартир: оценка берёт медиану всего района
def test_estimate_price_falls_back_to_district(tmp_path):
    result = execute_tool(
        "estimate_price", '{"listing_id": "200"}', small_table(), tmp_path / "log.jsonl"
    )
    assert result["basis"].startswith("whole district")
    assert result["deviation_pct"] == 0.0


# 15. Модель всё время просит инструменты: агент останавливается на лимите шагов
def test_agent_stops_at_step_limit(tmp_path):
    replies = [
        tool_call("get_district_stats", {"district": "Medeu"}, f"call_{i}")
        for i in range(MAX_STEPS + 3)
    ]
    fake = FakeToolLLM(replies)
    outcome = run_agent(
        "Цены в Медеу", chat_fn=fake, df=small_table(), log_path=tmp_path / "log.jsonl"
    )
    assert outcome["stop_reason"] == "max_steps"
    assert len(fake.seen) == MAX_STEPS
