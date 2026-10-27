import asyncio
import json
import logging
from collections.abc import Mapping
from email.utils import parsedate_to_datetime
from datetime import UTC, datetime
from typing import Any

import aiohttp


LOGGER = logging.getLogger(__name__)


class APIError(Exception):
    """A safe-to-display external API error."""


class BaseAPIClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        timeout_seconds: float,
        max_attempts: int,
    ) -> None:
        self.session = session
        self.timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self.max_attempts = max_attempts

    async def get_json(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        for attempt in range(self.max_attempts):
            try:
                async with self.session.get(
                    url, params=params, headers=headers, timeout=self.timeout
                ) as response:
                    if response.status == 429:
                        if attempt + 1 == self.max_attempts:
                            raise APIError("Сервис ограничил частоту запросов. Попробуйте позже.")
                        delay = _retry_delay(response.headers.get("Retry-After"))
                        if delay is None or delay > 60:
                            raise APIError("Сервис ограничил частоту запросов. Попробуйте позже.")
                        await asyncio.sleep(delay)
                        continue
                    if response.status in {408, 500, 502, 503, 504}:
                        if attempt + 1 < self.max_attempts:
                            await asyncio.sleep(min(2**attempt, 5))
                            continue
                    if response.status == 401 or response.status == 403:
                        raise APIError(
                            "Внешний сервис отклонил запрос. Проверьте API-ключ и доступ."
                        )
                    if response.status >= 400:
                        raise APIError(f"Внешний сервис вернул ошибку HTTP {response.status}.")
                    try:
                        payload = await response.json(content_type=None)
                    except (aiohttp.ContentTypeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                        raise APIError("Внешний сервис вернул некорректный ответ.") from exc
                    if not isinstance(payload, dict):
                        raise APIError("Внешний сервис вернул ответ неожиданного формата.")
                    return payload
            except APIError:
                raise
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                if attempt + 1 == self.max_attempts:
                    LOGGER.warning("External API request failed: %s", type(exc).__name__)
                    raise APIError("Не удалось связаться с внешним сервисом. Попробуйте позже.") from exc
                await asyncio.sleep(min(2**attempt, 5))
        raise APIError("Не удалось получить ответ от внешнего сервиса.")


def _retry_delay(value: str | None) -> float | None:
    if not value:
        return 1.0
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            return max(0.0, (retry_at - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None
