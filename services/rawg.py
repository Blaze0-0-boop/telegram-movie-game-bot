import logging
from typing import Any

import aiohttp

from models import MediaItem
from services.api_client import APIError, BaseAPIClient


LOGGER = logging.getLogger(__name__)
RAWG_GENRES = {
    "Экшен": "action",
    "Приключения": "adventure",
    "Инди": "indie",
    "Ролевые": "role-playing-games-rpg",
    "Стратегии": "strategy",
    "Шутеры": "shooter",
    "Гонки": "racing",
    "Спорт": "sports",
}
RAWG_BASE_URL = "https://api.rawg.io/api"


class RAWGClient(BaseAPIClient):
    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        *,
        timeout_seconds: float = 15,
        max_attempts: int = 3,
    ) -> None:
        super().__init__(session, timeout_seconds=timeout_seconds, max_attempts=max_attempts)
        self.api_key = api_key

    async def search_games(self, genre: str, page: int, page_size: int) -> list[MediaItem]:
        genre_slug = RAWG_GENRES.get(genre)
        if genre_slug is None:
            raise ValueError("Unsupported RAWG genre")
        if not self.api_key:
            raise APIError("Не задан RAWG_API_KEY в файле .env.")
        payload = await self.get_json(
            f"{RAWG_BASE_URL}/games",
            params={
                "key": self.api_key,
                "genres": genre_slug,
                "page": page,
                "page_size": page_size,
            },
        )
        results = payload.get("results")
        if not isinstance(results, list):
            raise APIError("RAWG вернул список игр в неожиданном формате.")
        games = []
        for raw in results[:page_size]:
            item = _parse_game(raw)
            if item is not None:
                games.append(item)
        return games


def _parse_game(raw: Any) -> MediaItem | None:
    if not isinstance(raw, dict):
        return None
    external_id, title = raw.get("id"), raw.get("name")
    if external_id is None or not isinstance(title, str) or not title.strip():
        LOGGER.debug("Skipping incomplete RAWG game result")
        return None
    genres_raw = raw.get("genres", [])
    genres = tuple(
        genre["name"]
        for genre in genres_raw
        if isinstance(genre, dict) and isinstance(genre.get("name"), str)
    ) if isinstance(genres_raw, list) else ()
    platforms_raw = raw.get("platforms", [])
    platforms = tuple(
        platform["platform"]["name"]
        for platform in platforms_raw
        if isinstance(platform, dict)
        and isinstance(platform.get("platform"), dict)
        and isinstance(platform["platform"].get("name"), str)
    ) if isinstance(platforms_raw, list) else ()
    rating = raw.get("rating")
    return MediaItem(
        provider="rawg",
        content_type="game",
        external_id=str(external_id),
        title=title.strip(),
        genres=genres,
        release_date=raw.get("released") if isinstance(raw.get("released"), str) else None,
        rating=float(rating) if isinstance(rating, (int, float)) else None,
        platforms=platforms,
        description=raw.get("description_raw") if isinstance(raw.get("description_raw"), str) else None,
        image_url=raw.get("background_image") if isinstance(raw.get("background_image"), str) else None,
        detail_url=raw.get("website") if isinstance(raw.get("website"), str) else (
            f"https://rawg.io/games/{raw['slug']}" if isinstance(raw.get("slug"), str) else None
        ),
    )
