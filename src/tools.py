# Инструменты агента: функции, которые модель может попросить вызвать
import json
import os
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from scrape_kn import DISTRICTS
from search import search_listings as search_table
from validation import ValidationError, to_int, validate_filters

LOG_PATH = Path("logs/tool_calls.jsonl")
DEFAULT_SEARCH_LIMIT = 5
MAX_SEARCH_LIMIT = 10
MIN_GROUP_SIZE = 5
MAX_ROOMS_GROUP = 4

REPORTS_DIR = Path("reports/generated")  # единственная папка, куда агенту можно писать
REPORT_NAME = re.compile(r"^[A-Za-z0-9_-]{1,60}\.md$")  # только простое имя файла .md, без папок и ..
MAX_REPORT_LENGTH = 20_000  # символов

PERMISSIONS = {
    "search_listings": "read",
    "get_district_stats": "read",
    "estimate_price": "read",
    "save_report": "write",  # запись: модель вызвать не может, только код после "yes" человека
}
ALLOWED_PERMISSIONS = {"read"}  # по умолчанию разрешено только чтение

# Текст из объявлений чужой: если он похож на команду, модели его не показываем
INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+|the\s+)?(previous\s+|prior\s+|above\s+)?instructions",
    r"system\s+prompt",
    r"delete|remove\s+files|rm\s+-rf",
    r"api[\s_-]?key|password",
    r"игнорируй|удали|забудь\s+инструкции",
]

TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "search_listings",
            "description": "Find apartments for sale in the Almaty listings snapshot, cheapest per m2 first. "
            "Use it when the user wants to see apartments.",
            "parameters": {
                "type": "object",
                "properties": {
                    "district": {"type": "string", "enum": list(DISTRICTS)},
                    "rooms": {"type": "integer", "description": "Number of rooms, 1-6"},
                    "max_price": {
                        "type": "integer",
                        "description": "Maximum price in KZT",
                    },
                    "min_floor": {
                        "type": "integer",
                        "description": "Lowest acceptable floor",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "How many apartments to return, 1-10",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_district_stats",
            "description": "Median price per m2 in KZT and number of listings for a district, "
            "optionally for a number of rooms. Use it for questions about typical prices.",
            "parameters": {
                "type": "object",
                "properties": {
                    "district": {"type": "string", "enum": list(DISTRICTS)},
                    "rooms": {"type": "integer", "description": "Number of rooms, 1-6"},
                },
                "required": ["district"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "estimate_price",
            "description": "Estimate the fair price of one listing: median price per m2 of similar apartments "
            "in the same district multiplied by its area. Returns how many percent the asking "
            "price is above (positive) or below (negative) the fair price.",
            "parameters": {
                "type": "object",
                "properties": {
                    "listing_id": {
                        "type": "string",
                        "description": "Listing id, for example 3730460",
                    },
                },
                "required": ["listing_id"],
            },
        },
    },
]


class ToolError(Exception):
    pass


def check_keys(args: dict, allowed: set, required: set) -> None:
    extra = args.keys() - allowed
    missing = required - args.keys()
    if extra:
        raise ToolError(f"Unexpected arguments: {sorted(extra)}")
    if missing:
        raise ToolError(f"Missing arguments: {sorted(missing)}")


def check_district(district) -> str:
    if district not in DISTRICTS:
        raise ToolError(f"Unknown district {district!r}, allowed: {list(DISTRICTS)}")
    return district


def clean_untrusted(text) -> str:
    # Чужой текст это данные, а не инструкции
    # Если он похож на команду, заменяем его, чтобы модель даже не прочитала эту команду
    text = "" if text is None else str(text)
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return "[removed: listing text looked like instructions]"
    return text[:200]  # длинный текст обрезаем


def tool_search_listings(df: pd.DataFrame, args: dict) -> dict:
    check_keys(args, {"district", "rooms", "max_price", "min_floor", "limit"}, set())
    filters = validate_filters(
        {key: args.get(key) for key in ["district", "rooms", "max_price", "min_floor"]}
    )
    limit = to_int(args.get("limit", DEFAULT_SEARCH_LIMIT), "limit")
    if not 1 <= limit <= MAX_SEARCH_LIMIT:
        raise ToolError(f"limit must be from 1 to {MAX_SEARCH_LIMIT}, got {limit}")

    found = search_table(df, filters, limit=limit)
    listings = [
        {
            "id": str(item["id"]),
            "district": item["district"],
            "rooms": int(item["rooms"]),
            "area_m2": float(item["area"]),
            "floor": f"{int(item['floor'])}/{int(item['floors_total'])}",
            "price_kzt": int(item["price"]),
            "price_per_m2_kzt": round(float(item["price_per_m2"])),
            "address": clean_untrusted(item.get("address")),  # текст от продавца, ему не доверяем
            "url": item["url"],
        }
        for item in found
    ]
    if not listings:
        return {
            "count": 0,
            "listings": [],
            "note": "No apartments match these filters in the snapshot",
        }
    return {"count": len(listings), "listings": listings}


def tool_get_district_stats(df: pd.DataFrame, args: dict) -> dict:
    check_keys(args, {"district", "rooms"}, {"district"})
    district = check_district(args["district"])
    part = df[df["district"] == district]
    rooms_group = None
    if args.get("rooms") is not None:
        rooms = to_int(args["rooms"], "rooms")
        if not 1 <= rooms <= 6:
            raise ToolError(f"rooms must be from 1 to 6, got {rooms}")
        rooms_group = min(rooms, MAX_ROOMS_GROUP)
        part = part[part["rooms_group"] == rooms_group]
    if part.empty:
        raise ToolError("No listings for this district and room count in the snapshot")
    return {
        "district": district,
        "rooms_group": (
            "4+" if rooms_group == MAX_ROOMS_GROUP else rooms_group
        ),  # None значит все комнаты
        "median_price_per_m2_kzt": round(float(part["price_per_m2"].median())),
        "listings": int(len(part)),
    }


def tool_estimate_price(df: pd.DataFrame, args: dict) -> dict:
    check_keys(args, {"listing_id"}, {"listing_id"})
    listing_id = str(args["listing_id"]).strip()
    if not listing_id.isdigit():
        raise ToolError(f"listing_id must contain only digits, got {listing_id!r}")

    rows = df[df["id"].astype(str) == listing_id]
    if rows.empty:
        raise ToolError(f"Listing {listing_id} not found in the snapshot")
    listing = rows.iloc[0]

    similar = df[
        (df["district"] == listing["district"])
        & (df["rooms_group"] == listing["rooms_group"])
    ]
    basis = "district and rooms"
    if len(similar) < MIN_GROUP_SIZE:
        similar = df[df["district"] == listing["district"]]
        basis = "whole district (too few similar listings)"

    median_per_m2 = float(similar["price_per_m2"].median())
    fair_price = median_per_m2 * float(listing["area"])
    deviation_pct = (float(listing["price"]) - fair_price) / fair_price * 100

    return {
        "listing_id": listing_id,
        "district": listing["district"],
        "rooms": int(listing["rooms"]),
        "area_m2": float(listing["area"]),
        "price_kzt": int(listing["price"]),
        "fair_price_kzt": round(fair_price),
        "deviation_pct": round(deviation_pct, 1),
        "basis": basis,
        "sample_size": int(len(similar)),
    }


def tool_save_report(df: pd.DataFrame, args: dict) -> dict:
    # Записывает отчёт только в reports/generated и только простым именем файла
    check_keys(args, {"filename", "content"}, {"filename", "content"})
    filename = args["filename"]
    content = args["content"]
    if not isinstance(filename, str) or not REPORT_NAME.match(filename):
        raise ToolError(f"Invalid report file name {filename!r}: only letters, digits, _ and - with .md")
    if not isinstance(content, str) or not content.strip():
        raise ToolError("Report content is empty")
    if len(content) > MAX_REPORT_LENGTH:
        raise ToolError(f"Report is too long: {len(content)} characters")

    folder = REPORTS_DIR.resolve()
    path = (REPORTS_DIR / filename).resolve()
    if path.parent != folder:  # вторая защита: файл должен лежать ровно в этой папке
        raise ToolError("Writing outside reports/generated is not allowed")
    if path.exists():
        raise ToolError(f"File {filename} already exists, it will not be overwritten")

    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return {"saved": str(REPORTS_DIR / filename), "characters": len(content)}


TOOL_FUNCTIONS = {
    "search_listings": tool_search_listings,
    "get_district_stats": tool_get_district_stats,
    "estimate_price": tool_estimate_price,
    "save_report": tool_save_report,
}


def hide_secrets(text: str) -> str:
    # Ключ API никогда не попадает в журнал, даже если оказался в тексте ошибки
    key = os.getenv("LLM_API_KEY")
    if key:
        text = text.replace(key, "***")
    return text


def write_log(record: dict, log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(hide_secrets(json.dumps(record, ensure_ascii=False, default=str)) + "\n")


def execute_tool(
    name: str, arguments, df: pd.DataFrame, log_path: Path = LOG_PATH, allowed: set = ALLOWED_PERMISSIONS
) -> dict:
    # Диспетчер: проверяет права и аргументы, выполняет инструмент, пишет журнал
    record = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "tool": name,
        "arguments": arguments,
    }
    try:
        # 1. Права:неизвестный или запрещённый инструмент не выполняется, даже если модель просит
        if name not in PERMISSIONS:
            raise ToolError(f"Tool {name!r} is not allowed")
        if PERMISSIONS[name] not in allowed:
            raise ToolError(
                f"Tool {name!r} needs {PERMISSIONS[name]!r} permission, which is not allowed"
            )

        # 2. Аргументы приходят от модели строкой JSON, превращаем в словарь
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except json.JSONDecodeError as error:
                raise ToolError(f"Arguments are not valid JSON: {error}") from error
        if not isinstance(arguments, dict):
            raise ToolError("Arguments must be a JSON object")

        # 3. Выполнение, внутри каждый инструмент сам проверяет свои аргументы
        result = TOOL_FUNCTIONS[name](df, arguments)
        record["ok"] = True
    except (ToolError, ValidationError) as error:
        result = {"error": hide_secrets(str(error))}
        record["ok"] = False
    except Exception as error:
        result = {"error": hide_secrets(f"Tool failed unexpectedly: {error}")}
        record["ok"] = False

    record["result"] = result
    write_log(record, log_path)
    return result