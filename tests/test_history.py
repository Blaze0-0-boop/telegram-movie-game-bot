from pathlib import Path

from models import MediaItem
from storage import JSONStorage


def test_history_keeps_recommendations_and_separate_game_statuses(tmp_path: Path) -> None:
    storage = JSONStorage(Path(tmp_path) / "users.json")
    game = MediaItem("rawg", "game", "rawg-1", "Example game", ("Экшен",))
    recommendation = storage.add_recommendation(17, game, "Экшен")

    assert storage.update_recommendation_status(17, recommendation["id"], "played")
    assert storage.update_recommendation_status(17, recommendation["id"], "completed")

    user = storage.get_user(17)
    assert len(user["recommendation_history"]) == 1
    assert user["recommendation_history"][0]["status"] == "completed"
    assert user["played_games"][0]["status"] == "played"
    assert user["completed_games"][0]["status"] == "completed"
