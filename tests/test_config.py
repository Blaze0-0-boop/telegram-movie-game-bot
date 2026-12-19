from pathlib import Path

from config import PROJECT_DIR, Settings


def test_storage_path_defaults_when_unset(monkeypatch) -> None:
    monkeypatch.delenv("STORAGE_PATH", raising=False)
    settings = Settings.from_env()
    assert settings.storage_path == PROJECT_DIR / "storage" / "users.json"


def test_storage_path_respects_env_override(monkeypatch) -> None:
    custom_path = Path("/data/users.json")
    monkeypatch.setenv("STORAGE_PATH", str(custom_path))
    settings = Settings.from_env()
    assert settings.storage_path == custom_path
