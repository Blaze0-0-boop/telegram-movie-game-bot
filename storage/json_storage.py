import json
import os
import shutil
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from models import MediaItem


SCHEMA_VERSION = 1
DEFAULT_SETTINGS = {
    "language": "ru",
    "exclude_played_games": True,
    "exclude_completed_games": True,
    "exclude_recent_recommendations": True,
    "history_page_size": 10,
}


class StorageError(Exception):
    """Raised when user data cannot safely be read or written."""


class JSONStorage:
    def __init__(self, path: Path, history_limit: int = 500) -> None:
        self.path = Path(path)
        self.backup_path = self.path.with_suffix(self.path.suffix + ".bak")
        self.history_limit = history_limit
        self._lock = threading.RLock()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.path.exists():
                self._write_new(self._empty_database())
        except OSError as exc:
            raise StorageError("Cannot initialize user database") from exc

    @staticmethod
    def _empty_database() -> dict[str, Any]:
        return {"schema_version": SCHEMA_VERSION, "users": {}}

    def _read_file(self, path: Path) -> dict[str, Any]:
        try:
            text = path.read_text(encoding="utf-8")
            data = self._empty_database() if not text.strip() else json.loads(text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StorageError(f"Cannot read JSON storage at {path}") from exc
        return self._validate(data)

    @staticmethod
    def _validate(data: Any) -> dict[str, Any]:
        if (
            not isinstance(data, dict)
            or data.get("schema_version") != SCHEMA_VERSION
            or not isinstance(data.get("users"), dict)
        ):
            raise StorageError("User database has an unsupported or invalid structure")
        for user_id, user in data["users"].items():
            if not isinstance(user_id, str) or not isinstance(user, dict):
                raise StorageError("User database contains an invalid user")
            if (
                not isinstance(user.get("settings"), dict)
                or not isinstance(user.get("watched_movies"), list)
                or not isinstance(user.get("played_games"), list)
                or not isinstance(user.get("completed_games"), list)
                or not isinstance(user.get("recommendation_history"), list)
            ):
                raise StorageError(f"User {user_id} has an invalid data structure")
            settings = user["settings"]
            if (
                any(not isinstance(settings.get(key), bool) for key in (
                    "exclude_played_games",
                    "exclude_completed_games",
                    "exclude_recent_recommendations",
                ))
                or not isinstance(settings.get("language"), str)
                or not isinstance(settings.get("history_page_size"), int)
                or isinstance(settings.get("history_page_size"), bool)
                or settings["history_page_size"] < 1
            ):
                raise StorageError(f"User {user_id} has invalid settings")
            for list_name, content_type in (
                ("watched_movies", "movie"),
                ("played_games", "game"),
                ("completed_games", "game"),
            ):
                if not all(
                    isinstance(record, dict)
                    and record.get("content_type") == content_type
                    and all(isinstance(record.get(key), str) for key in (
                        "provider", "external_id", "title", "marked_at", "status"
                    ))
                    for record in user[list_name]
                ):
                    raise StorageError(f"User {user_id} has invalid records in {list_name}")
            if "favorites" not in user:
                user["favorites"] = []
            if not isinstance(user["favorites"], list) or not all(
                isinstance(record, dict)
                and record.get("content_type") in {"movie", "game"}
                and all(isinstance(record.get(key), str) for key in (
                    "provider", "external_id", "title", "added_at"
                ))
                for record in user["favorites"]
            ):
                raise StorageError(f"User {user_id} has invalid records in favorites")
            if not all(
                isinstance(record, dict)
                and all(isinstance(record.get(key), str) for key in (
                    "id", "content_type", "provider", "external_id", "title",
                    "genre", "recommended_at", "status",
                ))
                and record.get("content_type") in {"movie", "game"}
                and isinstance(record.get("user_id"), int)
                and str(record["user_id"]) == user_id
                for record in user["recommendation_history"]
            ):
                raise StorageError(f"User {user_id} has invalid recommendation history")
        return data

    def _load(self) -> dict[str, Any]:
        return self._read_file(self.path)

    def _write_new(self, data: dict[str, Any]) -> None:
        self._atomic_write(self.path, data)

    @staticmethod
    def _atomic_write(path: Path, data: dict[str, Any]) -> None:
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                json.dump(data, temporary_file, ensure_ascii=False, indent=2)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, path)
        except OSError as exc:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise StorageError("Cannot write user database") from exc

    def _save(self, data: dict[str, Any]) -> None:
        self._validate(data)
        if self.path.exists():
            self._read_file(self.path)
            backup_temp: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    dir=self.backup_path.parent, suffix=".tmp", delete=False
                ) as backup_file:
                    backup_temp = Path(backup_file.name)
                shutil.copyfile(self.path, backup_temp)
                self._read_file(backup_temp)
                os.replace(backup_temp, self.backup_path)
            except OSError as exc:
                if backup_temp is not None:
                    backup_temp.unlink(missing_ok=True)
                raise StorageError("Cannot safely create user database backup") from exc
            except StorageError:
                if backup_temp is not None:
                    backup_temp.unlink(missing_ok=True)
                raise
        self._atomic_write(self.path, data)

    def restore_from_backup(self) -> None:
        """Explicitly restore a valid backup without overwriting that backup."""
        with self._lock:
            restored = self._read_file(self.backup_path)
            self._atomic_write(self.path, restored)

    def ensure_user(self, user_id: int) -> dict[str, Any]:
        key = str(user_id)
        with self._lock:
            data = self._load()
            if key not in data["users"]:
                data["users"][key] = {
                    "settings": DEFAULT_SETTINGS.copy(),
                    "watched_movies": [],
                    "played_games": [],
                    "completed_games": [],
                    "favorites": [],
                    "recommendation_history": [],
                }
                self._save(data)
            return json.loads(json.dumps(data["users"][key]))

    def get_user(self, user_id: int) -> dict[str, Any]:
        return self.ensure_user(user_id)

    def update_settings(self, user_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        allowed = set(DEFAULT_SETTINGS)
        if set(changes) - allowed:
            raise ValueError("Unsupported user setting")
        with self._lock:
            data = self._load()
            is_new_user = str(user_id) not in data["users"]
            user = self._user(data, user_id)
            if not is_new_user and all(
                user["settings"].get(key) == value for key, value in changes.items()
            ):
                return json.loads(json.dumps(user["settings"]))
            user["settings"].update(changes)
            self._save(data)
            return json.loads(json.dumps(user["settings"]))

    def add_recommendation(
        self, user_id: int, item: MediaItem, genre: str
    ) -> dict[str, Any]:
        with self._lock:
            data = self._load()
            user = self._user(data, user_id)
            recommendation = {
                "id": uuid4().hex,
                "user_id": user_id,
                "content_type": item.content_type,
                "provider": item.provider,
                "external_id": item.external_id,
                "title": item.title,
                "genre": genre,
                "recommended_at": datetime.now(UTC).isoformat(),
                "status": "recommended",
                "media": item.to_dict(),
            }
            user["recommendation_history"].append(recommendation)
            self._trim(user)
            self._save(data)
            return recommendation.copy()

    def update_recommendation_status(
        self, user_id: int, recommendation_id: str, status: str
    ) -> bool:
        allowed_statuses = {"watched", "played", "completed"}
        if status not in allowed_statuses:
            raise ValueError("Unsupported recommendation status")
        with self._lock:
            data = self._load()
            user = self._user(data, user_id)
            recommendation = next(
                (
                    record
                    for record in user["recommendation_history"]
                    if record.get("id") == recommendation_id
                ),
                None,
            )
            if recommendation is None:
                return False
            if recommendation["content_type"] == "movie" and status != "watched":
                return False
            if recommendation["content_type"] == "game" and status == "watched":
                return False
            if recommendation["status"] == status:
                return True
            allowed_transitions = {
                "recommended": {"watched", "played", "completed"},
                "played": {"completed"},
            }
            if status not in allowed_transitions.get(recommendation["status"], set()):
                return False
            recommendation["status"] = status
            item = {
                "provider": recommendation["provider"],
                "content_type": recommendation["content_type"],
                "external_id": recommendation["external_id"],
                "title": recommendation["title"],
                "marked_at": datetime.now(UTC).isoformat(),
                "status": status,
            }
            list_name = {
                "watched": "watched_movies",
                "played": "played_games",
                "completed": "completed_games",
            }[status]
            self._add_unique(user[list_name], item)
            self._save(data)
            return True

    def is_recommendation_owned(self, user_id: int, recommendation_id: str) -> bool:
        with self._lock:
            user = self._load()["users"].get(str(user_id))
            return bool(
                user
                and any(
                    record.get("id") == recommendation_id
                    for record in user["recommendation_history"]
                )
            )

    def update_status_for_record(
        self, user_id: int, recommendation_id: str, status: str
    ) -> bool:
        return self.update_recommendation_status(user_id, recommendation_id, status)

    def toggle_favorite(self, user_id: int, recommendation_id: str) -> tuple[bool, bool]:
        with self._lock:
            data = self._load()
            user = self._user(data, user_id)
            recommendation = next(
                (
                    record
                    for record in user["recommendation_history"]
                    if record.get("id") == recommendation_id
                ),
                None,
            )
            if recommendation is None:
                return False, False
            identity = (
                recommendation["provider"],
                recommendation["content_type"],
                recommendation["external_id"],
            )
            favorites = user["favorites"]
            remaining = [
                record
                for record in favorites
                if (record.get("provider"), record.get("content_type"), record.get("external_id"))
                != identity
            ]
            if len(remaining) != len(favorites):
                user["favorites"] = remaining
                self._save(data)
                return True, False
            media = recommendation.get("media") if isinstance(recommendation.get("media"), dict) else {}
            favorites.append({
                "provider": recommendation["provider"],
                "content_type": recommendation["content_type"],
                "external_id": recommendation["external_id"],
                "title": recommendation["title"],
                "genre": str(recommendation.get("genre", "")),
                "detail_url": str(media.get("detail_url") or ""),
                "added_at": datetime.now(UTC).isoformat(),
            })
            self._trim(user)
            self._save(data)
            return True, True

    def clear_category(self, user_id: int, category: str) -> int:
        status_by_category = {
            "watched_movies": "watched",
            "played_games": "played",
            "completed_games": "completed",
        }
        allowed = set(status_by_category) | {"recommendation_history", "favorites", "all_marked"}
        if category not in allowed:
            raise ValueError("Unsupported history category")
        with self._lock:
            data = self._load()
            user = self._user(data, user_id)
            if category == "all_marked":
                removed = sum(len(user[name]) for name in status_by_category)
                for name in status_by_category:
                    user[name] = []
                statuses_to_reset = set(status_by_category.values())
                for record in user["recommendation_history"]:
                    if record.get("status") in statuses_to_reset:
                        record["status"] = "recommended"
            elif category in status_by_category:
                removed = len(user[category])
                user[category] = []
                target_status = status_by_category[category]
                for record in user["recommendation_history"]:
                    if record.get("status") == target_status:
                        record["status"] = "recommended"
            else:
                removed = len(user[category])
                user[category] = []
            if removed > 0:
                self._save(data)
            return removed

    @staticmethod
    def _user(data: dict[str, Any], user_id: int) -> dict[str, Any]:
        user = data["users"].get(str(user_id))
        if user is None:
            user = {
                "settings": DEFAULT_SETTINGS.copy(),
                "watched_movies": [],
                "played_games": [],
                "completed_games": [],
                "favorites": [],
                "recommendation_history": [],
            }
            data["users"][str(user_id)] = user
        else:
            user.setdefault("favorites", [])
        return user

    @staticmethod
    def _add_unique(records: list[dict[str, Any]], item: dict[str, Any]) -> None:
        identity = (item["provider"], item["content_type"], item["external_id"])
        if not any(
            (record.get("provider"), record.get("content_type"), record.get("external_id"))
            == identity
            for record in records
        ):
            records.append(item)

    def _trim(self, user: dict[str, Any]) -> None:
        history = user["recommendation_history"]
        if len(history) > self.history_limit:
            del history[: len(history) - self.history_limit]
        for name in ("watched_movies", "played_games", "completed_games", "favorites"):
            records = user[name]
            if len(records) > self.history_limit:
                del records[: len(records) - self.history_limit]
