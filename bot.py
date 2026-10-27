import asyncio
import logging

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from config import Settings
from handlers import create_router
from services.rawg import RAWGClient
from services.recommender import Recommender
from services.tmdb import TMDBClient
from storage import JSONStorage


async def main() -> None:
    settings = Settings.from_env()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if not settings.bot_token:
        raise RuntimeError("BOT_TOKEN не задан. Создайте .env на основе .env.example.")
    if not settings.tmdb_api_key:
        raise RuntimeError("TMDB_API_KEY не задан. Добавьте API Key (v3 auth) TMDB в файл .env.")
    storage = JSONStorage(settings.storage_path, history_limit=settings.history_limit)
    timeout = aiohttp.ClientTimeout(total=settings.api_timeout_seconds)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        tmdb = TMDBClient(
            session, settings.tmdb_api_key,
            timeout_seconds=settings.api_timeout_seconds,
            max_attempts=settings.api_max_attempts,
        )
        rawg = RAWGClient(
            session, settings.rawg_api_key,
            timeout_seconds=settings.api_timeout_seconds,
            max_attempts=settings.api_max_attempts,
        )
        recommender = Recommender(
            storage, tmdb.search_movies, rawg.search_games,
            max_pages=settings.api_max_pages,
            page_size=settings.api_page_size,
            recent_limit=settings.exclude_recent_recommendations,
        )
        bot = Bot(
            token=settings.bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        dispatcher = Dispatcher()
        dispatcher.include_router(create_router(storage, recommender, settings))
        try:
            await dispatcher.start_polling(bot)
        finally:
            await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Bot stopped")
