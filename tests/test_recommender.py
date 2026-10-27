from pathlib import Path

import pytest

from models import MediaItem
from services.api_client import APIError
from services.recommender import Recommender
from storage import JSONStorage


def media(external_id: str, content_type: str = "movie") -> MediaItem:
    return MediaItem(
        "tmdb" if content_type == "movie" else "rawg",
        content_type, external_id, f"Title {external_id}", ("Комедия",),
    )


@pytest.mark.asyncio
async def test_filters_watched_movies_and_selects_available_candidate(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    old = storage.add_recommendation(1, media("1"), "Комедия")
    storage.update_recommendation_status(1, old["id"], "watched")

    async def fetch(genre: str, page: int, size: int) -> list[MediaItem]:
        return [media("1"), media("2"), media("2")]

    recommender = Recommender(storage, fetch, fetch, max_pages=1, chooser=lambda items: items[0])
    chosen, _ = await recommender.recommend(1, "movie", "Комедия")
    assert chosen.external_id == "2"


@pytest.mark.asyncio
async def test_game_settings_control_played_and_completed_exclusions(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    storage.update_settings(1, {"exclude_recent_recommendations": False})
    for external_id, status in (("played", "played"), ("completed", "completed")):
        record = storage.add_recommendation(1, media(external_id, "game"), "Экшен")
        storage.update_recommendation_status(1, record["id"], status)

    async def fetch(genre: str, page: int, size: int) -> list[MediaItem]:
        return [media("played", "game"), media("completed", "game"), media("new", "game")]

    recommender = Recommender(storage, fetch, fetch, max_pages=1, chooser=lambda items: items[0])
    selected, _ = await recommender.recommend(1, "game", "Экшен")
    assert selected.external_id == "new"
    storage.update_settings(1, {"exclude_played_games": False, "exclude_completed_games": False})
    selected, _ = await recommender.recommend(1, "game", "Экшен")
    assert selected.external_id in {"played", "completed"}


@pytest.mark.asyncio
async def test_no_available_candidate_and_api_error_are_reported(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    storage.update_settings(1, {"exclude_recent_recommendations": False})

    async def empty(genre: str, page: int, size: int) -> list[MediaItem]:
        return []

    with pytest.raises(APIError, match="Подходящих вариантов"):
        await Recommender(storage, empty, empty).recommend(1, "movie", "Комедия")

    async def failed(genre: str, page: int, size: int) -> list[MediaItem]:
        raise APIError("network unavailable")

    with pytest.raises(APIError, match="network unavailable"):
        await Recommender(storage, failed, empty).recommend(1, "movie", "Комедия")


@pytest.mark.asyncio
async def test_other_variant_does_not_repeat_current_candidate(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    storage.update_settings(1, {"exclude_recent_recommendations": False})

    async def fetch(genre: str, page: int, size: int) -> list[MediaItem]:
        return [media("1"), media("2")]

    recommender = Recommender(storage, fetch, fetch, max_pages=1, chooser=lambda items: items[0])
    first, record = await recommender.recommend(1, "movie", "Комедия")
    second, _ = await recommender.recommend(
        1, "movie", "Комедия", exclude_recommendation_id=record["id"]
    )
    assert second.external_id != first.external_id


@pytest.mark.asyncio
async def test_random_choice_selects_from_available_pool(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")

    async def fetch(genre: str, page: int, size: int) -> list[MediaItem]:
        return [media("1"), media("2"), media("3")]

    recommender = Recommender(storage, fetch, fetch, max_pages=1)
    selected, _ = await recommender.recommend(1, "movie", "Комедия")
    assert selected.external_id in {"1", "2", "3"}
