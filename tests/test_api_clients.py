from typing import Any

import aiohttp
import pytest

from services.api_client import APIError, BaseAPIClient
from services.rawg import _parse_game
from services.tmdb import TMDBClient, _parse_movie


@pytest.mark.asyncio
async def test_api_client_handles_invalid_json() -> None:
    class FakeResponse:
        status = 200

        async def __aenter__(self) -> "FakeResponse":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def json(self, **kwargs: Any) -> Any:
            raise aiohttp.ContentTypeError(
                request_info=None, history=(), message="not json"
            )

    class FakeSession:
        def get(self, *args: Any, **kwargs: Any) -> FakeResponse:
            return FakeResponse()

    client = BaseAPIClient(FakeSession(), timeout_seconds=1, max_attempts=1)  # type: ignore[arg-type]
    with pytest.raises(APIError, match="некорректный ответ"):
        await client.get_json("https://example.invalid")


@pytest.mark.asyncio
async def test_api_client_reports_timeout_without_retrying_forever() -> None:
    class FakeSession:
        def get(self, *args: Any, **kwargs: Any) -> Any:
            raise TimeoutError

    client = BaseAPIClient(FakeSession(), timeout_seconds=1, max_attempts=1)  # type: ignore[arg-type]
    with pytest.raises(APIError, match="связаться"):
        await client.get_json("https://example.invalid")


@pytest.mark.asyncio
async def test_api_client_reports_http_authentication_error() -> None:
    class FakeResponse:
        status = 401

        async def __aenter__(self) -> "FakeResponse":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

    class FakeSession:
        def get(self, *args: Any, **kwargs: Any) -> FakeResponse:
            return FakeResponse()

    client = BaseAPIClient(FakeSession(), timeout_seconds=1, max_attempts=1)  # type: ignore[arg-type]
    with pytest.raises(APIError, match="отклонил запрос"):
        await client.get_json("https://example.invalid")


def test_parsers_handle_missing_optional_image_description_rating() -> None:
    movie = _parse_movie({"id": 10, "title": "Test"})
    game = _parse_game({"id": 20, "name": "Test"})
    assert movie is not None and movie.image_url is None and movie.rating is None
    assert movie.description is None
    assert game is not None and game.image_url is None and game.rating is None
    assert game.description is None


def test_parsers_reject_results_without_required_identity() -> None:
    assert _parse_movie({"title": "No id"}) is None
    assert _parse_game({"id": 1, "name": ""}) is None


def test_tmdb_parser_normalizes_movie_data() -> None:
    movie = _parse_movie(
        {
            "id": 123,
            "title": "Test Movie",
            "release_date": "2020-05-06",
            "genre_ids": [35],
            "vote_average": 8.2,
            "overview": "A test plot.",
            "poster_path": "/poster.jpg",
        }
    )
    assert movie is not None
    assert movie.provider == "tmdb"
    assert movie.external_id == "123"
    assert movie.release_date == "2020-05-06"
    assert movie.genres == ("Комедия",)
    assert movie.rating == 8.2
    assert movie.description == "A test plot."
    assert movie.image_url == "https://image.tmdb.org/t/p/w500/poster.jpg"
    assert movie.detail_url == "https://www.themoviedb.org/movie/123"


@pytest.mark.asyncio
async def test_tmdb_search_uses_genre_and_api_key() -> None:
    class FakeResponse:
        status = 200
        headers: dict[str, str] = {}

        async def __aenter__(self) -> "FakeResponse":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def json(self, **kwargs: Any) -> dict[str, Any]:
            return {
                "results": [{"id": 123, "title": "Test Movie", "genre_ids": [35]}],
            }

    class FakeSession:
        request_kwargs: dict[str, Any] = {}

        def get(self, *args: Any, **kwargs: Any) -> FakeResponse:
            self.request_kwargs = kwargs
            return FakeResponse()

    session = FakeSession()
    client = TMDBClient(
        session, "test-key", timeout_seconds=1, max_attempts=1  # type: ignore[arg-type]
    )
    movies = await client.search_movies("Комедия", page=2, page_size=10)

    params = session.request_kwargs["params"]
    assert params["api_key"] == "test-key"
    assert params["with_genres"] == 35
    assert params["language"] == "ru-RU"
    assert params["page"] == 2
    assert len(movies) == 1 and movies[0].external_id == "123"


@pytest.mark.asyncio
async def test_tmdb_rejects_unknown_genre() -> None:
    class FakeResponse:
        status = 200
        headers: dict[str, str] = {}

        async def __aenter__(self) -> "FakeResponse":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

    class FakeSession:
        pass

    client = TMDBClient(
        FakeSession(), "test-key", timeout_seconds=1, max_attempts=1  # type: ignore[arg-type]
    )
    with pytest.raises(ValueError, match="Unsupported TMDB genre"):
        await client.search_movies("Неизвестный жанр", page=1, page_size=10)


@pytest.mark.asyncio
async def test_tmdb_requires_api_key() -> None:
    class FakeSession:
        pass

    client = TMDBClient(FakeSession(), "", timeout_seconds=1, max_attempts=1)  # type: ignore[arg-type]
    with pytest.raises(APIError, match="TMDB_API_KEY"):
        await client.search_movies("Комедия", page=1, page_size=10)
