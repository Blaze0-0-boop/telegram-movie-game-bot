from dataclasses import asdict, dataclass
from typing import Any, Literal


ContentType = Literal["movie", "game"]


@dataclass(frozen=True, slots=True)
class MediaItem:
    provider: str
    content_type: ContentType
    external_id: str
    title: str
    genres: tuple[str, ...]
    release_date: str | None = None
    rating: float | None = None
    platforms: tuple[str, ...] = ()
    description: str | None = None
    image_url: str | None = None
    detail_url: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["genres"] = list(self.genres)
        result["platforms"] = list(self.platforms)
        return result
