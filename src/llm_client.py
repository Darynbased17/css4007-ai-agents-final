import os
import sys

from dotenv import load_dotenv
from openai import OpenAI, OpenAIError

load_dotenv()

BASE_URL = "https://openrouter.ai/api/v1"
TIMEOUT_SECONDS = 30

class LLMError(Exception):
    pass


def chat(
    messages: list[dict],
    model: str | None = None,
    temperature: float = 0.0,
    json_mode: bool = False,
) -> dict:
    api_key = os.getenv("LLM_API_KEY")
    if not api_key:
        raise LLMError(
            "LLM_API_KEY is not set: copy .env.example to .env and put your key there"
        )
    model = model or os.getenv("LLM_MODEL")  # модель из аргумента, иначе из .env
    if not model:
        raise LLMError("LLM_MODEL is not set in .env")

    client = OpenAI(
        base_url=BASE_URL, api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=0
    )

    extra = {}
    if json_mode:
        extra["response_format"] = {
            "type": "json_object"
        }

    try:
        response = client.chat.completions.create(
            model=model, messages=messages, temperature=temperature, **extra
        )
    except OpenAIError as error:
        # Нет сети, неверный ключ, кончились деньги, таймаут: всё сюда
        raise LLMError(f"API call failed: {error}") from error

    if not response.choices:
        raise LLMError("API returned no answer")

    usage = response.usage  # расчет сколько токенов ушло, для подсчёта стоимости
    return {
        "text": response.choices[0].message.content or "",
        "model": model,
        "input_tokens": usage.prompt_tokens if usage else 0,
        "output_tokens": usage.completion_tokens if usage else 0,
    }


def chat_with_tools(
    messages: list[dict], tools: list[dict], model: str | None = None
) -> dict:
    api_key = os.getenv("LLM_API_KEY")
    if not api_key:
        raise LLMError(
            "LLM_API_KEY is not set: copy .env.example to .env and put your key there"
        )
    model = model or os.getenv("LLM_MODEL")
    if not model:
        raise LLMError("LLM_MODEL is not set in .env")

    client = OpenAI(
        base_url=BASE_URL, api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=0
    )
    try:
        response = client.chat.completions.create(
            model=model, messages=messages, tools=tools, temperature=0.0
        )
    except OpenAIError as error:
        raise LLMError(f"API call failed: {error}") from error

    if not response.choices:
        raise LLMError("API returned no answer")

    message = response.choices[0].message
    tool_calls = []
    for call in (
        message.tool_calls or []
    ):  # если модель ничего не просит, tool_calls пустой
        tool_calls.append(
            {
                "id": call.id,
                "name": call.function.name,
                "arguments": call.function.arguments,  # строка JSON, проверять будет код
            }
        )

    usage = response.usage
    return {
        "content": message.content or "",
        "tool_calls": tool_calls,
        "input_tokens": usage.prompt_tokens if usage else 0,
        "output_tokens": usage.completion_tokens if usage else 0,
    }


if __name__ == "__main__":
    try:
        answer = chat([{"role": "user", "content": "Say hello in one word"}])
    except LLMError as error:
        print(f"Error: {error}")
        sys.exit(1)  # код 1 значит, что программа завершилась с ошибкой
    print(f"Model: {answer['model']}")
    print(f"Answer: {answer['text']}")
    print(f"Tokens: {answer['input_tokens']} in, {answer['output_tokens']} out")
