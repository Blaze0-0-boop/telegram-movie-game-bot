import logging
from typing import Any

import aiohttp

from models import MediaItem
from services.api_client import APIError, BaseAPIClient


LOGGER = logging.getLogger(__name__)
TMDB_GENRES = {
    "Комедия": 35,
    "Боевик": 28,
    "Фантастика": 878,
    "Детектив": 9648,
    "Ужасы": 27,
    "Драма": 18,
    "Приключения": 12,
    "Анимация": 16,
}
TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE_URL = "https://image.tmdb.org/t/p/w500"


class TMDBClient(BaseAPIClient):
    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        *,
        timeout_seconds: float = 15,
        max_attempts: int = 3,
    ) -> None:
        super().__init__(session, timeout_seconds=timeout_seconds, max_attempts=max_attempts)
        self.api_key = api_key.strip()

    async def search_movies(self, genre: str, page: int, page_size: int) -> list[MediaItem]:
        genre_id = TMDB_GENRES.get(genre)
        if genre_id is None:
            raise ValueError("Unsupported TMDB genre")
        if page < 1 or page_size < 1:
            raise ValueError("Page and page size must be positive")
        if not self.api_key:
            raise APIError("Не задан TMDB_API_KEY в файле .env.")

        payload = await self.get_json(
            f"{TMDB_BASE_URL}/discover/movie",
            params={
                "api_key": self.api_key,
                "with_genres": genre_id,
                "language": "ru-RU",
                "page": page,
                "include_adult": "false",
                "sort_by": "popularity.desc",
            },
        )
        results = payload.get("results")
        if not isinstance(results, list):
            raise APIError("TMDB вернул список фильмов в неожиданном формате.")
        return [
            item
            for raw in results[:page_size]
            if (item := _parse_movie(raw)) is not None
        ]


def _parse_movie(raw: Any) -> MediaItem | None:
    if not isinstance(raw, dict):
        return None
    external_id = raw.get("id")
    title = raw.get("title")
    if external_id is None or not isinstance(title, str) or not title.strip():
        LOGGER.debug("Skipping incomplete TMDB movie result")
        return None

    genre_ids = raw.get("genre_ids")
    genres = tuple(
        name
        for name, genre_id in TMDB_GENRES.items()
        if isinstance(genre_ids, list) and genre_id in genre_ids
    )
    rating_raw = raw.get("vote_average")
    release_date = raw.get("release_date")
    poster_path = raw.get("poster_path")
    overview = raw.get("overview")
    return MediaItem(
        provider="tmdb",
        content_type="movie",
        external_id=str(external_id),
        title=title.strip(),
        genres=genres,
        release_date=release_date if isinstance(release_date, str) and release_date else None,
        rating=float(rating_raw) if isinstance(rating_raw, (int, float)) else None,
        description=overview if isinstance(overview, str) and overview.strip() else None,
        image_url=(
            f"{TMDB_IMAGE_BASE_URL}{poster_path}"
            if isinstance(poster_path, str) and poster_path.startswith("/")
            else None
        ),
        detail_url=f"https://www.themoviedb.org/movie/{external_id}",
    )
