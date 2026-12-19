from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    tmdb_api_key: str
    rawg_api_key: str
    about_owner_id: int | None
    about_name: str
    about_age: str
    about_hobby: str
    about_country: str
    about_school: str
    log_level: str
    api_timeout_seconds: float
    api_max_attempts: int
    api_max_pages: int
    api_page_size: int
    history_limit: int
    user_cooldown_seconds: float
    exclude_recent_recommendations: int
    storage_path: Path

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(PROJECT_DIR / ".env")
        raw_storage_path = os.getenv("STORAGE_PATH", "").strip()
        storage_path = (
            Path(raw_storage_path)
            if raw_storage_path
            else (PROJECT_DIR / "storage" / "users.json")
        )
        return cls(
            bot_token=os.getenv("BOT_TOKEN", "").strip(),
            tmdb_api_key=os.getenv("TMDB_API_KEY", "").strip(),
            rawg_api_key=os.getenv("RAWG_API_KEY", "").strip(),
            about_owner_id=_optional_positive_int("ABOUT_OWNER_ID"),
            about_name=os.getenv("ABOUT_NAME", "").strip(),
            about_age=os.getenv("ABOUT_AGE", "").strip(),
            about_hobby=os.getenv("ABOUT_HOBBY", "").strip(),
            about_country=os.getenv("ABOUT_COUNTRY", "").strip(),
            about_school=os.getenv("ABOUT_SCHOOL", "").strip(),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            api_timeout_seconds=_number("API_TIMEOUT_SECONDS", 15, float, minimum=0.1),
            api_max_attempts=_number("API_MAX_ATTEMPTS", 3, int, minimum=1),
            api_max_pages=_number("API_MAX_PAGES", 3, int, minimum=1),
            api_page_size=_number("API_PAGE_SIZE", 20, int, minimum=1, maximum=40),
            history_limit=_number("HISTORY_LIMIT", 500, int, minimum=10),
            user_cooldown_seconds=_number("USER_COOLDOWN_SECONDS", 2, float, minimum=0),
            exclude_recent_recommendations=_number(
                "EXCLUDE_RECENT_RECOMMENDATIONS", 3, int, minimum=0
            ),
            storage_path=storage_path,
        )


def _number(
    name: str,
    default: int | float,
    value_type: type[int] | type[float],
    *,
    minimum: int | float,
    maximum: int | None = None,
) -> int | float:
    raw_value = os.getenv(name)
    try:
        value = value_type(raw_value) if raw_value else default
    except ValueError as exc:
        raise ValueError(f"{name} must be a valid number") from exc
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{name} must be between {minimum} and {maximum or 'infinity'}")
    return value


def _optional_positive_int(name: str) -> int | None:
    raw_value = os.getenv(name, "").strip()
    if not raw_value:
        return None
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer") from exc
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value
