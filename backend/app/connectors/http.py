"""HTTP-клиент API маркетплейсов: таймаут 2 мин, до 5 попыток, повторы на 429 и 5xx, не более 2 запросов
одновременно к одному API (ТЗ, «Источники данных», правила для API; логика повторов — как fnOzon в M-коде).

Ключи передаются только в заголовках и никогда не попадают в текст ошибок и логи (правило 5).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.connectors.base import SourceError

RETRY_STATUSES = {429, 500, 502, 503, 504}
_semaphores: dict[str, threading.BoundedSemaphore] = {}
_sem_lock = threading.Lock()


class ApiError(SourceError):
    """Ошибка API: текст пригоден для «Контроля», без ключей."""

    def __init__(self, api: str, path: str, status: int | None, detail: str) -> None:
        self.status = status
        where = f"{api} {path}"
        super().__init__(f"{where}: HTTP {status} — {detail}" if status else f"{where}: {detail}")


def api_semaphore(name: str, limit: int) -> threading.BoundedSemaphore:
    with _sem_lock:
        if name not in _semaphores:
            _semaphores[name] = threading.BoundedSemaphore(limit)
        return _semaphores[name]


def retry_delay(status: int | None, attempt: int) -> float:
    """429 — 15 с × номер попытки; 5xx и сетевые ошибки — 2^попытка с."""
    return 15.0 * attempt if status == 429 else float(2**attempt)


class ApiClient:
    def __init__(
        self,
        name: str,
        base_url: str,
        headers: dict[str, str],
        *,
        timeout_s: float = 120.0,
        max_attempts: int = 5,
        max_concurrency: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.name = name
        self.max_attempts = max_attempts
        self.sleep = sleep
        self._sem = api_semaphore(name, max_concurrency)
        self._client = httpx.Client(
            base_url=base_url, headers=headers, timeout=timeout_s, transport=transport, follow_redirects=False
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ApiClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def request(self, method: str, path: str, *, json: Any = None, params: dict[str, Any] | None = None) -> Any:
        last: tuple[int | None, str] = (None, "")
        for attempt in range(1, self.max_attempts + 1):
            try:
                with self._sem:
                    resp = self._client.request(method, path, json=json, params=params)
            except httpx.TransportError as e:
                last = (None, f"сетевая ошибка ({e.__class__.__name__})")
                status: int | None = None
            else:
                status = resp.status_code
                if status == 200:
                    try:
                        return resp.json()
                    except ValueError as e:
                        raise ApiError(self.name, path, status, "ответ не JSON") from e
                if status not in RETRY_STATUSES:
                    raise ApiError(self.name, path, status, _error_text(resp))
                last = (status, _error_text(resp))
            if attempt < self.max_attempts:
                self.sleep(retry_delay(status, attempt))
        raise ApiError(self.name, path, last[0], f"{last[1]}; попыток: {self.max_attempts}")

    def post(self, path: str, body: Any, params: dict[str, Any] | None = None) -> Any:
        return self.request("POST", path, json=body, params=params)

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return self.request("GET", path, params=params)


def _error_text(resp: httpx.Response) -> str:
    """Короткое описание ошибки из тела ответа (без заголовков запроса, где лежат ключи)."""
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200] or resp.reason_phrase
    if isinstance(body, dict):
        for key in ("message", "error", "errors"):
            if key in body:
                return str(body[key])[:300]
    return str(body)[:300]
