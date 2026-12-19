import json
from pathlib import Path

from models import MediaItem
from storage import JSONStorage
from storage.json_storage import DEFAULT_SETTINGS, SCHEMA_VERSION


def test_backward_compatible_load_without_favorites(tmp_path: Path) -> None:
    db_path = tmp_path / "users.json"
    legacy_data = {
        "schema_version": SCHEMA_VERSION,
        "users": {
            "7": {
                "settings": DEFAULT_SETTINGS.copy(),
                "watched_movies": [],
                "played_games": [],
                "completed_games": [],
                "recommendation_history": [],
            }
        },
    }
    db_path.write_text(json.dumps(legacy_data), encoding="utf-8")

    storage = JSONStorage(db_path)
    user = storage.get_user(7)
    assert user["favorites"] == []


def test_toggle_favorite_add_remove_and_unknown(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    movie = MediaItem(
        provider="tmdb",
        content_type="movie",
        external_id="m42",
        title="Interstellar",
        genres=("Фантастика",),
        detail_url="https://www.themoviedb.org/movie/157336",
    )
    record = storage.add_recommendation(1, movie, "Фантастика")

    assert storage.toggle_favorite(1, "missing-id") == (False, False)

    assert storage.toggle_favorite(1, record["id"]) == (True, True)
    favorites = storage.get_user(1)["favorites"]
    assert len(favorites) == 1
    assert favorites[0]["title"] == "Interstellar"
    assert favorites[0]["detail_url"] == "https://www.themoviedb.org/movie/157336"

    assert storage.toggle_favorite(1, record["id"]) == (True, False)
    assert storage.get_user(1)["favorites"] == []


def test_clear_favorites_and_preserve_on_all_marked(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    game = MediaItem("rawg", "game", "g9", "Hollow Knight", genres=("Метроидвания",))
    record = storage.add_recommendation(1, game, "Метроидвания")
    assert storage.update_recommendation_status(1, record["id"], "played") is True
    assert storage.toggle_favorite(1, record["id"]) == (True, True)

    assert storage.clear_category(1, "all_marked") == 1
    user = storage.get_user(1)
    assert user["played_games"] == []
    assert len(user["favorites"]) == 1

    assert storage.clear_category(1, "favorites") == 1
    assert storage.get_user(1)["favorites"] == []
