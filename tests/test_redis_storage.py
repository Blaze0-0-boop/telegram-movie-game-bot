import json
import pytest

from models import MediaItem
from storage import StorageError, UpstashRedisStorage


class _FakeUpstashStorage(UpstashRedisStorage):
    def __init__(self, *, initial: str | None = None, error: str | None = None) -> None:
        super().__init__("https://example.upstash.io", "test-token", key="movie_game_bot:test")
        self.value = initial
        self.error = error
        self.last_method: str | None = None
        self.last_path: str | None = None

    def _request(self, method: str, path: str, body: bytes | None = None) -> dict:
        self.last_method = method
        self.last_path = path
        if self.error:
            raise StorageError(f"Upstash Redis error: {self.error}")
        if method == "GET":
            return {"result": self.value}
        if method == "POST":
            assert body is not None
            self.value = body.decode("utf-8")
            return {"result": "OK"}
        raise AssertionError(f"Unexpected method: {method}")


def test_redis_storage_roundtrip() -> None:
    store = _FakeUpstashStorage()
    user = store.ensure_user(42)
    assert user["watched_movies"] == []
    assert store.last_method == "POST"
    assert store.last_path == "set/movie_game_bot%3Atest"

    item = MediaItem(
        provider="tmdb",
        content_type="movie",
        external_id="101",
        title="Matrix",
        description="Sci-fi classic",
        release_date="1999-03-31",
        rating=8.7,
        genres=("Фантастика",),
    )
    record = store.add_recommendation(42, item, "Фантастика")
    assert store.update_status_for_record(42, record["id"], "watched") is True

    reloaded = json.loads(store.value or "{}")
    assert reloaded["users"]["42"]["watched_movies"][0]["title"] == "Matrix"


def test_redis_storage_rejects_corrupt_json() -> None:
    store = _FakeUpstashStorage(initial="{not-json")
    with pytest.raises(StorageError):
        store.get_user(42)


def test_redis_storage_propagates_errors() -> None:
    store = _FakeUpstashStorage(error="ERR boom")
    with pytest.raises(StorageError, match="ERR boom"):
        store.get_user(42)
