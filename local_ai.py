"""Local-only generation via the Ollama HTTP API."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import urllib.error
import urllib.request

MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")
API_URL = "http://127.0.0.1:11434/api/generate"
log = logging.getLogger(__name__)
_model_lock = asyncio.Lock()


class LocalAIError(RuntimeError):
    pass


class LocalAIResponseError(LocalAIError):
    """A malformed response can be retried without restarting the bot."""


def _post_ollama(prompt: str, *, json_mode: bool, num_ctx: int = 8192,
                 schema: dict | None = None, temperature: float = 0.3, num_predict: int = 4096, timeout: int = 260) -> str:
    model_name = os.getenv("OLLAMA_MODEL", MODEL)
    payload = {
        "model": model_name, "prompt": prompt, "stream": False, "think": False,
        "options": {"temperature": temperature, "num_ctx": num_ctx, "num_predict": num_predict},
        "keep_alive": "10m",
    }
    if json_mode:
        payload["format"] = schema if schema is not None else "json"
    req = urllib.request.Request(
        API_URL, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        # Never use a configured external HTTP proxy for the local endpoint.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        log.warning("Local generation HTTP status: %s", exc.code)
        raise LocalAIError("Не удалось запустить генерацию. Проверь работу модели на компьютере.") from exc
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
        log.warning("Local generation connection failure: %s", type(exc).__name__)
        raise LocalAIError("Не удалось связаться с моделью на компьютере. Попробуй позже.") from exc
    except json.JSONDecodeError as exc:
        raise LocalAIResponseError("Получен некорректный ответ модели.") from exc
    if not isinstance(data, dict) or data.get("error"):
        raise LocalAIError("Не удалось выполнить генерацию на компьютере.")
    if json_mode and data.get("done_reason") == "length":
        raise LocalAIResponseError("Ответ модели не завершён.")
    answer = data.get("response", "")
    log.warning("Ollama: done_reason=%s, response_chars=%s", data.get("done_reason"), len(answer) if isinstance(answer, str) else 0)
    if not isinstance(answer, str) or not answer.strip():
        raise LocalAIResponseError("Модель не сформировала ответ.")
    return answer.strip()


async def ask_text(prompt: str) -> str:
    async with _model_lock:
        return await asyncio.to_thread(_post_ollama, prompt, json_mode=False)


async def ask_json(prompt: str, *, schema: dict | None = None, temperature: float = 0.3) -> dict:
    async with _model_lock:
        raw = await asyncio.to_thread(_post_ollama, prompt, json_mode=True,
                                      schema=schema, temperature=temperature)
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I).strip()
    try:
        result = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LocalAIResponseError("Модель вернула неверный формат вопросов.") from exc
    if isinstance(result, list):
        result = {"questions": result}
    if not isinstance(result, dict):
        raise LocalAIResponseError("Модель вернула неверную структуру ответа.")
    return result


async def ask_dictionary_choice(prompt: str, schema: dict) -> dict:
    # Separate short request; preserve the existing literary API.
    try:
        await asyncio.wait_for(_model_lock.acquire(), timeout=15)
    except TimeoutError as exc:
        raise LocalAIError("Модель занята.") from exc
    try:
        raw = await asyncio.to_thread(_post_ollama, prompt + "\n/no_think",
            json_mode=True, schema=schema, temperature=0.0,
            num_ctx=4096, num_predict=128, timeout=90)
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise LocalAIResponseError("Неверный формат.")
        return result
    finally:
        _model_lock.release()
