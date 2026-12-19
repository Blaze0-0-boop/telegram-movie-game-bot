from pathlib import Path

import pytest

from models import MediaItem
from storage import JSONStorage


def _seed_user(storage: JSONStorage, user_id: int = 1) -> tuple[dict, dict, dict]:
    movie = MediaItem("tmdb", "movie", "m1", "Inception", genres=("Фантастика",))
    game1 = MediaItem("rawg", "game", "g1", "Hades", genres=("Экшен",))
    game2 = MediaItem("rawg", "game", "g2", "Celeste", genres=("Инди",))
    r_movie = storage.add_recommendation(user_id, movie, "Фантастика")
    r_game1 = storage.add_recommendation(user_id, game1, "Экшен")
    r_game2 = storage.add_recommendation(user_id, game2, "Инди")
    assert storage.update_recommendation_status(user_id, r_movie["id"], "watched") is True
    assert storage.update_recommendation_status(user_id, r_game1["id"], "played") is True
    assert storage.update_recommendation_status(user_id, r_game2["id"], "completed") is True
    return r_movie, r_game1, r_game2


def test_clear_individual_categories_resets_statuses(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    r_movie, r_game1, r_game2 = _seed_user(storage)

    assert storage.clear_category(1, "watched_movies") == 1
    user = storage.get_user(1)
    assert user["watched_movies"] == []
    assert len(user["played_games"]) == 1
    assert len(user["completed_games"]) == 1
    statuses = {r["id"]: r["status"] for r in user["recommendation_history"]}
    assert statuses[r_movie["id"]] == "recommended"
    assert statuses[r_game1["id"]] == "played"
    assert statuses[r_game2["id"]] == "completed"

    assert storage.clear_category(1, "played_games") == 1
    assert storage.clear_category(1, "completed_games") == 1
    user = storage.get_user(1)
    assert user["played_games"] == []
    assert user["completed_games"] == []
    statuses = {r["id"]: r["status"] for r in user["recommendation_history"]}
    assert all(s == "recommended" for s in statuses.values())


def test_clear_all_marked_preserves_recommendation_history(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    _seed_user(storage)

    removed = storage.clear_category(1, "all_marked")
    assert removed == 3
    user = storage.get_user(1)
    assert user["watched_movies"] == []
    assert user["played_games"] == []
    assert user["completed_games"] == []
    assert len(user["recommendation_history"]) == 3
    assert all(r["status"] == "recommended" for r in user["recommendation_history"])


def test_clear_recommendation_history_only(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    _seed_user(storage)

    assert storage.clear_category(1, "recommendation_history") == 3
    user = storage.get_user(1)
    assert user["recommendation_history"] == []
    assert len(user["watched_movies"]) == 1


def test_clear_category_rejects_invalid_name(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    with pytest.raises(ValueError, match="Unsupported history category"):
        storage.clear_category(1, "unknown")
