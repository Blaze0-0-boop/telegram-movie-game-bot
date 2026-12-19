import asyncio
import hmac
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import Update
from fastapi import FastAPI, Header, HTTPException, Request

from config import Settings
from handlers import create_router
from services.rawg import RAWGClient
from services.recommender import Recommender
from services.tmdb import TMDBClient
from storage import JSONStorage, UpstashRedisStorage


LOGGER = logging.getLogger(__name__)


def _redis_config() -> tuple[str | None, str | None]:
    url = os.getenv("UPSTASH_REDIS_REST_URL") or os.getenv("KV_REST_API_URL")
    token = os.getenv("UPSTASH_REDIS_REST_TOKEN") or os.getenv("KV_REST_API_TOKEN")
    return (url.strip() if url else None), (token.strip() if token else None)


def _build_storage(settings: Settings) -> tuple[JSONStorage, str]:
    redis_url, redis_token = _redis_config()
    if redis_url and redis_token:
        key = os.getenv("REDIS_STORAGE_KEY", "movie_game_bot:db").strip() or "movie_game_bot:db"
        return (
            UpstashRedisStorage(
                redis_url,
                redis_token,
                key=key,
                history_limit=settings.history_limit,
                timeout_seconds=min(settings.api_timeout_seconds, 10.0),
            ),
            "redis",
        )
    path = Path("/tmp/users.json") if os.getenv("VERCEL") else settings.storage_path
    return JSONStorage(path, history_limit=settings.history_limit), "file"


class _Runtime:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.session: aiohttp.ClientSession | None = None
        self.bot: Bot | None = None
        self.dispatcher: Dispatcher | None = None
        self.storage_mode: str = "uninitialized"

    async def get(self) -> tuple[Bot, Dispatcher]:
        current_loop = asyncio.get_running_loop()
        if (
            self.bot is not None
            and self.dispatcher is not None
            and self.session is not None
            and not self.session.closed
            and self.loop is current_loop
        ):
            return self.bot, self.dispatcher

        await self.close()

        settings = Settings.from_env()
        logging.basicConfig(
            level=getattr(logging, settings.log_level, logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        if not settings.bot_token:
            raise RuntimeError("BOT_TOKEN is not configured")
        if not settings.tmdb_api_key:
            raise RuntimeError("TMDB_API_KEY is not configured")

        storage, self.storage_mode = _build_storage(settings)
        timeout = aiohttp.ClientTimeout(total=settings.api_timeout_seconds)
        self.session = aiohttp.ClientSession(timeout=timeout)
        tmdb = TMDBClient(
            self.session,
            settings.tmdb_api_key,
            timeout_seconds=settings.api_timeout_seconds,
            max_attempts=settings.api_max_attempts,
        )
        rawg = RAWGClient(
            self.session,
            settings.rawg_api_key,
            timeout_seconds=settings.api_timeout_seconds,
            max_attempts=settings.api_max_attempts,
        )
        recommender = Recommender(
            storage,
            tmdb.search_movies,
            rawg.search_games,
            max_pages=settings.api_max_pages,
            page_size=settings.api_page_size,
            recent_limit=settings.exclude_recent_recommendations,
        )
        self.bot = Bot(
            token=settings.bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        self.dispatcher = Dispatcher()
        self.dispatcher.include_router(create_router(storage, recommender, settings))
        self.loop = current_loop
        return self.bot, self.dispatcher

    async def close(self) -> None:
        if self.bot is not None:
            try:
                await self.bot.session.close()
            except Exception as exc:
                LOGGER.warning("Error closing bot session: %s", type(exc).__name__)
            self.bot = None
        if self.session is not None:
            try:
                await self.session.close()
            except Exception as exc:
                LOGGER.warning("Error closing HTTP session: %s", type(exc).__name__)
            self.session = None
        self.dispatcher = None
        self.loop = None


_runtime = _Runtime()


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await _runtime.close()


app = FastAPI(lifespan=lifespan)


@app.get("/")
@app.get("/health")
async def health() -> dict[str, Any]:
    redis_url, redis_token = _redis_config()
    return {
        "status": "ok",
        "service": "telegram-movie-game-bot",
        "storage": "redis" if (redis_url and redis_token) else "file",
    }


@app.post("/api/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    expected_secret = os.getenv("WEBHOOK_SECRET", "").strip()
    if expected_secret:
        provided = x_telegram_bot_api_secret_token or ""
        if not hmac.compare_digest(provided, expected_secret):
            raise HTTPException(status_code=403, detail="Invalid webhook secret")

    bot, dispatcher = await _runtime.get()
    payload = await request.json()
    update = Update.model_validate(payload, context={"bot": bot})
    await dispatcher.feed_update(bot=bot, update=update)
    return {"ok": True}
