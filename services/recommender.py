import random
from collections.abc import Awaitable, Callable
from typing import Any

from models import MediaItem
from services.api_client import APIError
from storage import JSONStorage


Fetcher = Callable[[str, int, int], Awaitable[list[MediaItem]]]


class Recommender:
    def __init__(
        self,
        storage: JSONStorage,
        movie_fetcher: Fetcher,
        game_fetcher: Fetcher,
        *,
        max_pages: int = 3,
        page_size: int = 20,
        recent_limit: int = 3,
        chooser: Callable[[list[MediaItem]], MediaItem] = random.choice,
    ) -> None:
        self.storage = storage
        self.movie_fetcher = movie_fetcher
        self.game_fetcher = game_fetcher
        self.max_pages = max_pages
        self.page_size = page_size
        self.recent_limit = recent_limit
        self.chooser = chooser

    async def recommend(
        self,
        user_id: int,
        content_type: str,
        genre: str,
        *,
        exclude_recommendation_id: str | None = None,
    ) -> tuple[MediaItem, dict[str, Any]]:
        if content_type not in {"movie", "game"}:
            raise ValueError("Unsupported content type")
        user = self.storage.get_user(user_id)
        fetcher = self.movie_fetcher if content_type == "movie" else self.game_fetcher
        candidates: list[MediaItem] = []
        for page in range(1, self.max_pages + 1):
            candidates.extend(await fetcher(genre, page, self.page_size))
        unique = {self._identity(item): item for item in candidates if self._valid(item, content_type)}
        exclusions = self._excluded_items(user, content_type)
        if user["settings"].get("exclude_recent_recommendations", True):
            recent = user["recommendation_history"][-self.recent_limit:] if self.recent_limit else []
            exclusions.update(
                (record["provider"], record["content_type"], record["external_id"])
                for record in recent
                if record.get("content_type") == content_type
            )
        available = [item for identity, item in unique.items() if identity not in exclusions]
        if exclude_recommendation_id:
            current = next(
                (record for record in user["recommendation_history"]
                 if record.get("id") == exclude_recommendation_id),
                None,
            )
            if current and current.get("content_type") == content_type:
                available = [
                    item for item in available
                    if self._identity(item)
                    != (current["provider"], current["content_type"], current["external_id"])
                ]
        if not available:
            raise APIError("Подходящих вариантов не нашлось. Выберите другой жанр или измените настройки исключения.")
        selected = self.chooser(available)
        record = self.storage.add_recommendation(user_id, selected, genre)
        return selected, record

    @staticmethod
    def _valid(item: MediaItem, content_type: str) -> bool:
        return (
            item.content_type == content_type
            and bool(item.provider and item.external_id and item.title.strip())
        )

    @staticmethod
    def _identity(item: MediaItem) -> tuple[str, str, str]:
        return item.provider, item.content_type, item.external_id

    @classmethod
    def _excluded_items(
        cls, user: dict[str, Any], content_type: str
    ) -> set[tuple[str, str, str]]:
        if content_type == "movie":
            records = user["watched_movies"]
        else:
            records = []
            if user["settings"].get("exclude_played_games", True):
                records += user["played_games"]
            if user["settings"].get("exclude_completed_games", True):
                records += user["completed_games"]
        return {
            (record["provider"], content_type, record["external_id"])
            for record in records
            if record.get("provider") and record.get("external_id")
        }
