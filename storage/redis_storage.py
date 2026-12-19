import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .json_storage import JSONStorage, StorageError


class UpstashRedisStorage(JSONStorage):
    """Stores the validated user database JSON document in Upstash Redis over REST."""

    def __init__(
        self,
        rest_url: str,
        rest_token: str,
        *,
        key: str = "movie_game_bot:db",
        history_limit: int = 500,
        timeout_seconds: float = 5.0,
    ) -> None:
        self.rest_url = rest_url.rstrip("/")
        self.rest_token = rest_token.strip()
        self.key = key.strip()
        if not self.rest_url or not self.rest_token or not self.key:
            raise StorageError("Upstash Redis URL, token, and key are required")
        self.history_limit = history_limit
        self.timeout_seconds = timeout_seconds
        self._lock = threading.RLock()
        self._encoded_key = urllib.parse.quote(self.key, safe="")

    def _request(self, method: str, path: str, body: bytes | None = None) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.rest_url}/{path}",
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {self.rest_token}",
                "Content-Type": "text/plain; charset=utf-8",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw_body = response.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError, OSError, UnicodeDecodeError) as exc:
            raise StorageError("Cannot reach Upstash Redis storage") from exc
        try:
            payload = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            raise StorageError("Invalid response from Upstash Redis") from exc
        if not isinstance(payload, dict) or payload.get("error"):
            raise StorageError(f"Upstash Redis error: {payload.get('error') if isinstance(payload, dict) else 'unexpected payload'}")
        return payload

    def _load(self) -> dict[str, Any]:
        payload = self._request("GET", f"get/{self._encoded_key}")
        raw = payload.get("result")
        if raw is None:
            return self._empty_database()
        if not isinstance(raw, str):
            raise StorageError("Unexpected data type stored in Upstash Redis")
        if not raw.strip():
            return self._empty_database()
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StorageError("Cannot parse user database from Upstash Redis") from exc
        return self._validate(data)

    def _save(self, data: dict[str, Any]) -> None:
        self._validate(data)
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._request("POST", f"set/{self._encoded_key}", body=encoded)

    def restore_from_backup(self) -> None:
        raise StorageError("Backup restore is not supported for Upstash Redis storage")
