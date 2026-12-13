import os
import sys
import time

from dotenv import load_dotenv
from openai import APIConnectionError, InternalServerError, OpenAI, OpenAIError, RateLimitError

load_dotenv()

BASE_URL = "https://openrouter.ai/api/v1"
TIMEOUT_SECONDS = 30

MAX_API_RETRIES = 2  # временный сбой API повторяем 2 раза, потом сдаёмся
RETRY_DELAYS = [1, 2] 
RETRYABLE_ERRORS = (APIConnectionError, InternalServerError, RateLimitError) 


class LLMError(Exception):
    pass


def call_with_retry(request, sleep=time.sleep):
    # Вызывает request(); при временном сбое ждёт и повторяет, но не больше MAX_API_RETRIES раз
    # Неверный ключ или неверный запрос не повторяем: повтор их не исправит
    for attempt in range(MAX_API_RETRIES + 1):
        try:
            return request()
        except RETRYABLE_ERRORS as error:
            if attempt == MAX_API_RETRIES:
                raise LLMError(f"API call failed after {MAX_API_RETRIES + 1} attempts: {error}") from error
            sleep(RETRY_DELAYS[attempt])
        except OpenAIError as error:
            raise LLMError(f"API call failed: {error}") from error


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
    model = model or os.getenv("LLM_MODEL")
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

    response = call_with_retry(
        lambda: client.chat.completions.create(model=model, messages=messages, temperature=temperature, **extra)
    )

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
    response = call_with_retry(
        lambda: client.chat.completions.create(model=model, messages=messages, tools=tools, temperature=0.0)
    )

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