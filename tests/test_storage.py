import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from models import MediaItem
from storage import JSONStorage, StorageError


def movie(external_id: str = "1") -> MediaItem:
    return MediaItem("tmdb", "movie", external_id, "Film", ("Комедия",))


def test_creates_database_and_registers_separate_users(tmp_path: Path) -> None:
    path = tmp_path / "users.json"
    storage = JSONStorage(path)
    first = storage.ensure_user(10)
    storage.ensure_user(20)
    assert first["settings"]["language"] == "ru"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["users"]) == {"10", "20"}
    assert data["schema_version"] == 1


def test_setting_existing_default_registers_new_user(tmp_path: Path) -> None:
    path = tmp_path / "users.json"
    storage = JSONStorage(path)
    storage.update_settings(42, {"exclude_played_games": True})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["users"]["42"]["settings"]["exclude_played_games"] is True


def test_persists_history_between_storage_instances(tmp_path: Path) -> None:
    path = tmp_path / "users.json"
    storage = JSONStorage(path)
    storage.ensure_user(1)
    record = storage.add_recommendation(1, movie(), "Комедия")
    storage.update_recommendation_status(1, record["id"], "watched")
    reloaded = JSONStorage(path)
    user = reloaded.get_user(1)
    assert len(user["recommendation_history"]) == 1
    assert len(user["watched_movies"]) == 1


def test_repeated_status_does_not_duplicate_record(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    record = storage.add_recommendation(1, movie(), "Комедия")
    assert storage.update_recommendation_status(1, record["id"], "watched")
    assert storage.update_recommendation_status(1, record["id"], "watched")
    assert len(storage.get_user(1)["watched_movies"]) == 1


def test_only_owner_can_update_recommendation(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    record = storage.add_recommendation(1, movie(), "Комедия")
    assert not storage.update_recommendation_status(2, record["id"], "watched")
    assert storage.get_user(1)["recommendation_history"][0]["status"] == "recommended"


def test_corrupt_json_is_not_replaced_and_backup_can_restore(tmp_path: Path) -> None:
    path = tmp_path / "users.json"
    storage = JSONStorage(path)
    storage.ensure_user(1)
    storage.ensure_user(2)
    backup = storage.backup_path.read_text(encoding="utf-8")
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(StorageError):
        storage.get_user(3)
    assert path.read_text(encoding="utf-8") == "{broken"
    storage.restore_from_backup()
    assert json.loads(path.read_text(encoding="utf-8"))["users"].keys() == {"1"}
    assert storage.backup_path.read_text(encoding="utf-8") == backup


def test_played_game_can_later_be_completed(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")
    game = MediaItem("rawg", "game", "42", "Game", ())
    record = storage.add_recommendation(1, game, "Экшен")
    assert storage.update_recommendation_status(1, record["id"], "played")
    assert storage.update_recommendation_status(1, record["id"], "completed")
    user = storage.get_user(1)
    assert user["recommendation_history"][0]["status"] == "completed"
    assert len(user["played_games"]) == 1
    assert len(user["completed_games"]) == 1


def test_history_limit_is_enforced(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json", history_limit=2)
    for index in range(3):
        storage.add_recommendation(
            1, MediaItem("tmdb", "movie", str(index), f"Film {index}", ()), "Комедия"
        )
    history = storage.get_user(1)["recommendation_history"]
    assert [item["external_id"] for item in history] == ["1", "2"]


def test_concurrent_updates_in_one_process_are_not_lost(tmp_path: Path) -> None:
    storage = JSONStorage(tmp_path / "users.json")

    def add(index: int) -> None:
        storage.add_recommendation(
            1,
            MediaItem("tmdb", "movie", str(index), f"Film {index}", ()),
            "Комедия",
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(add, range(30)))
    assert len(storage.get_user(1)["recommendation_history"]) == 30


def test_empty_file_is_initialized_safely(tmp_path: Path) -> None:
    path = tmp_path / "users.json"
    path.write_text("", encoding="utf-8")
    assert JSONStorage(path).get_user(1)["recommendation_history"] == []
