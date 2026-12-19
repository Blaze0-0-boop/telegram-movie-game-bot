import logging
import time
from html import escape
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from services.api_client import APIError
from services.rawg import RAWG_GENRES
from services.recommender import Recommender
from services.tmdb import TMDB_GENRES
from storage import JSONStorage, StorageError


LOGGER = logging.getLogger(__name__)
MENU = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="🎬 Фильмы"), KeyboardButton(text="🎮 Игры")],
        [KeyboardButton(text="📚 Моя история"), KeyboardButton(text="⚙️ Настройки")],
        [KeyboardButton(text="⭐ Избранное"), KeyboardButton(text="ℹ️ Помощь")],
    ],
    resize_keyboard=True,
)


HISTORY_CATEGORIES = (
    ("watched_movies", "Просмотренные фильмы"),
    ("played_games", "Сыгранные игры"),
    ("completed_games", "Пройденные игры"),
    ("favorites", "⭐ Избранное"),
    ("recommendation_history", "Последние рекомендации"),
)
CLEAR_LABELS = {
    **dict(HISTORY_CATEGORIES),
    "all_marked": "Все просмотренные фильмы и игры",
}


def create_router(
    storage: JSONStorage,
    recommender: Recommender,
    settings: Any,
) -> Router:
    router = Router(name="movie-game-bot")
    cooldowns: dict[int, float] = {}

    async def tell_error(message: Message | None, error: Exception) -> None:
        LOGGER.warning("Bot action failed: %s", type(error).__name__)
        if message:
            text = (
                str(error)
                if isinstance(error, APIError)
                else "Не удалось безопасно сохранить данные. Проверьте файл базы и журналы."
            )
            await message.answer(text)

    async def show_genres(target: Message, content_type: str) -> None:
        genre_map = TMDB_GENRES if content_type == "movie" else RAWG_GENRES
        buttons = [
            [InlineKeyboardButton(text=label, callback_data=f"genre:{content_type}:{label}")]
            for label in genre_map
        ]
        buttons.append([InlineKeyboardButton(text="↩️ Назад", callback_data="menu")])
        await target.answer(
            "Выберите жанр фильма:" if content_type == "movie" else "Выберите жанр игры:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )

    async def recommend(
        user_id: int, content_type: str, genre: str, *, omit_id: str | None = None
    ) -> tuple[Any, Any]:
        now = time.monotonic()
        if now - cooldowns.get(user_id, 0) < settings.user_cooldown_seconds:
            raise APIError("Слишком часто. Пожалуйста, подождите немного.")
        cooldowns[user_id] = now
        return await recommender.recommend(
            user_id, content_type, genre, exclude_recommendation_id=omit_id
        )

    async def send_card(
        message: Message,
        user_id: int,
        genre: str,
        content_type: str,
        *,
        omit_id: str | None = None,
    ) -> None:
        item, record = await recommend(user_id, content_type, genre, omit_id=omit_id)
        caption = _format_card(item, genre)
        buttons = []
        if content_type == "movie":
            buttons.append(InlineKeyboardButton(
                text="✅ Я посмотрел", callback_data=f"status:watched:{record['id']}"
            ))
        else:
            buttons.extend([
                InlineKeyboardButton(text="✅ Я сыграл", callback_data=f"status:played:{record['id']}"),
                InlineKeyboardButton(text="🏆 Я прошёл", callback_data=f"status:completed:{record['id']}"),
            ])
        buttons.append(InlineKeyboardButton(
            text="⭐ В избранное",
            callback_data=f"fav:{record['id']}",
        ))
        buttons.append(InlineKeyboardButton(
            text="🔄 Другой вариант",
            callback_data=f"again:{content_type}:{genre}:{record['id']}",
        ))
        if item.detail_url:
            buttons.append(InlineKeyboardButton(text="🔗 Подробнее", url=item.detail_url))
        buttons.append(InlineKeyboardButton(text="↩️ В меню", callback_data="menu"))
        markup = InlineKeyboardMarkup(inline_keyboard=[
            buttons[i:i + 2] for i in range(0, len(buttons), 2)
        ])
        if item.image_url:
            try:
                await message.answer_photo(
                    photo=item.image_url, caption=caption, reply_markup=markup
                )
                return
            except TelegramAPIError as exc:
                LOGGER.info("Image delivery failed (%s); sending text card", type(exc).__name__)
        await message.answer(caption, reply_markup=markup)

    @router.message(CommandStart())
    async def start(message: Message) -> None:
        try:
            storage.ensure_user(message.from_user.id)
            await message.answer(
                "Привет! Я помогу выбрать фильм или игру по жанру. "
                "История рекомендаций сохраняется между запусками.",
                reply_markup=MENU,
            )
        except StorageError as exc:
            await tell_error(message, exc)

    @router.message(Command("help"))
    @router.message(F.text == "ℹ️ Помощь")
    async def help_message(message: Message) -> None:
        await message.answer(
            "Выберите фильмы или игры, затем жанр. "
            "В карточке можно отметить просмотр/игру "
            "или запросить другой вариант. Команды: /start, /help, /favorites, /history, /about, /cancel.\n\n"
            "Данные о фильмах предоставляются TMDB."
        )

    @router.message(Command("myid"))
    async def my_id(message: Message) -> None:
        if message.chat.type != "private":
            await message.answer("Откройте бота в личном чате, чтобы посмотреть свой Telegram ID.")
            return
        await message.answer(f"Ваш Telegram ID: <code>{message.from_user.id}</code>")

    @router.message(Command("about"))
    async def about(message: Message) -> None:
        if (
            message.chat.type != "private"
            or settings.about_owner_id is None
            or message.from_user.id != settings.about_owner_id
        ):
            await message.answer("Эта команда доступна только владельцу бота в личном чате.")
            return
        profile = (
            settings.about_name,
            settings.about_age,
            settings.about_hobby,
            settings.about_country,
            settings.about_school,
        )
        if not all(profile):
            await message.answer(
                "Сначала заполните ABOUT_NAME, ABOUT_AGE, ABOUT_HOBBY, "
                "ABOUT_COUNTRY и ABOUT_SCHOOL в локальном файле .env."
            )
            return
        text = (
            f"Меня зовут {escape(settings.about_name)}, мне {escape(settings.about_age)} лет.\n"
            f"Я живу в {escape(settings.about_country)} и учусь в {escape(settings.about_school)}.\n"
            f"Моё хобби: {escape(settings.about_hobby)}."
        )
        await message.answer(text)

    @router.message(Command("cancel"))
    async def cancel(message: Message) -> None:
        await message.answer("Действие отменено.", reply_markup=MENU)

    @router.message(Command("favorites"))
    @router.message(F.text == "⭐ Избранное")
    async def favorites_menu(message: Message) -> None:
        try:
            user = storage.get_user(message.from_user.id)
            text, markup = _render_history_page(user, "favorites", 1)
            await message.answer(text, reply_markup=markup)
        except StorageError as exc:
            await tell_error(message, exc)

    @router.message(Command("history"))
    @router.message(F.text == "📚 Моя история")
    async def history(message: Message) -> None:
        try:
            user = storage.get_user(message.from_user.id)
            await message.answer(
                "Выберите раздел истории:",
                reply_markup=_history_menu_markup(user),
            )
        except StorageError as exc:
            await tell_error(message, exc)

    @router.message(F.text == "🎬 Фильмы")
    async def movies(message: Message) -> None:
        await show_genres(message, "movie")

    @router.message(F.text == "🎮 Игры")
    async def games(message: Message) -> None:
        await show_genres(message, "game")

    @router.message(F.text == "⚙️ Настройки")
    async def settings_menu(message: Message) -> None:
        try:
            user = storage.get_user(message.from_user.id)
            await message.answer(
                "Настройки исключения игр и повторов:",
                reply_markup=_settings_keyboard(user["settings"]),
            )
        except StorageError as exc:
            await tell_error(message, exc)

    @router.message()
    async def unknown(message: Message) -> None:
        await message.answer("Используйте кнопки меню или команду /help.", reply_markup=MENU)

    @router.callback_query(F.data.startswith("genre:"))
    async def genre_selected(query: CallbackQuery) -> None:
        await query.answer()
        parts = (query.data or "").split(":", 2)
        if len(parts) != 3 or not query.message:
            return
        content_type, genre = parts[1], parts[2]
        genre_map = TMDB_GENRES if content_type == "movie" else RAWG_GENRES
        if content_type not in {"movie", "game"} or genre not in genre_map:
            return
        try:
            await send_card(query.message, query.from_user.id, genre, content_type)
        except (APIError, StorageError) as exc:
            await tell_error(query.message, exc)

    @router.callback_query(F.data.startswith("again:"))
    async def another(query: CallbackQuery) -> None:
        await query.answer()
        parts = (query.data or "").split(":", 3)
        if len(parts) != 4 or not query.message:
            return
        _, content_type, genre, recommendation_id = parts
        genre_map = TMDB_GENRES if content_type == "movie" else RAWG_GENRES
        if content_type not in {"movie", "game"} or genre not in genre_map:
            return
        try:
            await send_card(
                query.message, query.from_user.id, genre, content_type,
                omit_id=recommendation_id,
            )
        except (APIError, StorageError) as exc:
            await tell_error(query.message, exc)

    @router.callback_query(F.data.startswith("status:"))
    async def mark_status(query: CallbackQuery) -> None:
        await query.answer()
        parts = (query.data or "").split(":", 2)
        if len(parts) != 3:
            return
        status, recommendation_id = parts[1:]
        if status not in {"watched", "played", "completed"}:
            return
        try:
            changed = storage.update_status_for_record(
                query.from_user.id, recommendation_id, status
            )
            if not changed:
                if query.message:
                    await query.message.answer("Рекомендация устарела или недоступна.")
            elif query.message:
                await query.message.answer("Готово! Статус сохранён.")
        except StorageError as exc:
            await tell_error(query.message, exc)

    @router.callback_query(F.data.startswith("setting:"))
    async def update_setting(query: CallbackQuery) -> None:
        await query.answer()
        parts = (query.data or "").split(":", 2)
        if len(parts) != 3:
            return
        _, key, value_text = parts
        if key not in {
            "exclude_played_games", "exclude_completed_games", "exclude_recent_recommendations"
        } or value_text not in {"0", "1"}:
            return
        try:
            values = storage.update_settings(query.from_user.id, {key: value_text == "1"})
            if query.message:
                try:
                    await query.message.edit_reply_markup(
                        reply_markup=_settings_keyboard(values)
                    )
                except TelegramBadRequest as exc:
                    if "message is not modified" not in str(exc).lower():
                        raise
        except StorageError as exc:
            await tell_error(query.message, exc)

    @router.callback_query(F.data.startswith("fav:"))
    async def toggle_favorite_callback(query: CallbackQuery) -> None:
        recommendation_id = (query.data or "").partition(":")[2]
        if not recommendation_id:
            await query.answer()
            return
        try:
            found, added = storage.toggle_favorite(query.from_user.id, recommendation_id)
            if not found:
                await query.answer("Рекомендация устарела или недоступна.", show_alert=False)
                return
            await query.answer(
                "⭐ Добавлено в избранное!" if added else "Убрано из избранного.",
                show_alert=False,
            )
            if query.message and query.message.reply_markup:
                target_cb = f"fav:{recommendation_id}"
                new_label = "💔 Убрать из избранного" if added else "⭐ В избранное"
                new_rows = [
                    [
                        btn.model_copy(update={"text": new_label})
                        if btn.callback_data == target_cb
                        else btn
                        for btn in row
                    ]
                    for row in query.message.reply_markup.inline_keyboard
                ]
                try:
                    await query.message.edit_reply_markup(
                        reply_markup=InlineKeyboardMarkup(inline_keyboard=new_rows)
                    )
                except TelegramBadRequest as exc:
                    if "message is not modified" not in str(exc).lower():
                        raise
        except StorageError as exc:
            await query.answer()
            await tell_error(query.message, exc)

    @router.callback_query(F.data.startswith("history:"))
    async def history_page(query: CallbackQuery) -> None:
        await query.answer()
        parts = (query.data or "").split(":", 2)
        if len(parts) != 3 or not query.message:
            return
        category, page_text = parts[1:]
        if category not in dict(HISTORY_CATEGORIES) or not page_text.isdigit():
            return
        try:
            user = storage.get_user(query.from_user.id)
            text, markup = _render_history_page(user, category, int(page_text))
            await query.message.answer(text, reply_markup=markup)
        except StorageError as exc:
            await tell_error(query.message, exc)

    @router.callback_query(F.data.startswith("page-size:"))
    async def page_size_setting(query: CallbackQuery) -> None:
        await query.answer()
        size_text = (query.data or "").partition(":")[2]
        if size_text not in {"5", "10", "20"}:
            return
        try:
            values = storage.update_settings(
                query.from_user.id, {"history_page_size": int(size_text)}
            )
            if query.message:
                try:
                    await query.message.edit_reply_markup(
                        reply_markup=_settings_keyboard(values)
                    )
                except TelegramBadRequest as exc:
                    if "message is not modified" not in str(exc).lower():
                        raise
        except StorageError as exc:
            await tell_error(query.message, exc)

    @router.callback_query(F.data == "history-menu")
    async def history_menu_callback(query: CallbackQuery) -> None:
        await query.answer()
        try:
            if query.message:
                user = storage.get_user(query.from_user.id)
                await query.message.answer(
                    "Выберите раздел истории:",
                    reply_markup=_history_menu_markup(user),
                )
        except StorageError as exc:
            await tell_error(query.message, exc)

    @router.callback_query(F.data.startswith("clear-ask:"))
    async def clear_history_ask(query: CallbackQuery) -> None:
        await query.answer()
        category = (query.data or "").partition(":")[2]
        if category not in CLEAR_LABELS or not query.message:
            return
        label = CLEAR_LABELS[category]
        markup = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да, очистить", callback_data=f"clear-confirm:{category}")],
            [InlineKeyboardButton(text="↩️ Отмена", callback_data="history-menu")],
        ])
        await query.message.answer(
            f"Точно очистить «{label}»? Это действие нельзя отменить.",
            reply_markup=markup,
        )

    @router.callback_query(F.data.startswith("clear-confirm:"))
    async def clear_history_confirm(query: CallbackQuery) -> None:
        await query.answer()
        category = (query.data or "").partition(":")[2]
        if category not in CLEAR_LABELS or not query.message:
            return
        try:
            storage.clear_category(query.from_user.id, category)
            user = storage.get_user(query.from_user.id)
            await query.message.answer(
                "Готово! Раздел очищен.",
                reply_markup=_history_menu_markup(user),
            )
        except StorageError as exc:
            await tell_error(query.message, exc)

    @router.callback_query(F.data == "menu")
    async def menu_callback(query: CallbackQuery) -> None:
        await query.answer()
        if query.message:
            await query.message.answer("Главное меню:", reply_markup=MENU)

    return router


def _format_card(item: Any, genre: str) -> str:
    year = item.release_date[:4] if item.release_date else "не указан"
    rating = f"{item.rating:.1f}" if item.rating is not None else "нет данных"
    lines = [
        f"<b>{escape(item.title)}</b>",
        f"Жанр: {escape(', '.join(item.genres) or genre)}",
        f"Год: {escape(year)}",
        f"Рейтинг: {rating}",
    ]
    if item.platforms:
        lines.append(f"Платформы: {escape(', '.join(item.platforms))}")
    if item.description:
        description = item.description.strip()
        if len(description) > 700:
            description = description[:697].rstrip() + "..."
        lines.append(escape(description))
    if item.content_type == "movie":
        lines.extend([
            'Данные предоставлены <a href="https://www.themoviedb.org">TMDB</a>.',
            "This product uses the TMDB API but is not endorsed, certified, or otherwise "
            "approved by TMDB.",
        ])
    else:
        lines.append('Данные об игре предоставлены <a href="https://rawg.io">RAWG</a>.')
    return "\n".join(lines)


def _render_history_page(
    user: dict[str, Any], category: str, page_number: int
) -> tuple[str, InlineKeyboardMarkup]:
    categories = dict(HISTORY_CATEGORIES)
    records = (
        list(reversed(user[category]))
        if category in {"recommendation_history", "favorites"}
        else user[category]
    )
    page_size = user["settings"].get("history_page_size", 10)
    page_count = max(1, (len(records) + page_size - 1) // page_size)
    page = min(max(1, page_number), page_count)
    start_index = (page - 1) * page_size
    lines = [f"<b>{categories[category]}</b> — страница {page}/{page_count}"]
    current_records = records[start_index:start_index + page_size]
    if not current_records:
        lines.append("Здесь пока нет записей.")
    elif category == "favorites":
        for record in current_records:
            icon = "🎬 " if record.get("content_type") == "movie" else "🎮 "
            title = escape(str(record.get("title", "Без названия")))
            detail_url = str(record.get("detail_url") or "").strip()
            if detail_url.startswith(("http://", "https://")):
                lines.append(f"{icon}<a href=\"{escape(detail_url, quote=True)}\">{title}</a>")
            else:
                lines.append(f"{icon}{title}")
    else:
        lines.extend(
            f"• {escape(str(record.get('title', 'Без названия')))}"
            + (f" — {escape(str(record.get('status', 'recommended')))}"
               if category == "recommendation_history" else "")
            for record in current_records
        )
    nav = []
    if page > 1:
        nav.append(InlineKeyboardButton(
            text="⬅️", callback_data=f"history:{category}:{page - 1}"
        ))
    if page < page_count:
        nav.append(InlineKeyboardButton(
            text="➡️", callback_data=f"history:{category}:{page + 1}"
        ))
    buttons = [nav] if nav else []
    if records:
        buttons.append([InlineKeyboardButton(
            text="🗑 Очистить этот раздел",
            callback_data=f"clear-ask:{category}",
        )])
    buttons.append([InlineKeyboardButton(text="↩️ Разделы", callback_data="history-menu")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


def _history_menu_markup(user: dict[str, Any]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=f"{label} ({len(user[key])})",
            callback_data=f"history:{key}:1",
        )]
        for key, label in HISTORY_CATEGORIES
    ]
    if any(user[key] for key in ("watched_movies", "played_games", "completed_games")):
        rows.append([InlineKeyboardButton(
            text="🗑 Обнулить фильмы и игры",
            callback_data="clear-ask:all_marked",
        )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _settings_keyboard(values: dict[str, Any]) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(
            text=f"{'✅' if values[key] else '❌'} {label}",
            callback_data=f"setting:{key}:{int(not values[key])}",
        )]
        for key, label in (
            ("exclude_played_games", "Исключать сыгранные игры"),
            ("exclude_completed_games", "Исключать пройденные игры"),
            ("exclude_recent_recommendations", "Не повторять последние рекомендации"),
        )
    ]
    options = (5, 10, 20)
    current_size = values["history_page_size"]
    next_size = options[(options.index(current_size) + 1) % len(options)] if current_size in options else 10
    buttons.append([InlineKeyboardButton(
        text=f"📄 Записей на странице: {current_size}",
        callback_data=f"page-size:{next_size}",
    )])
    buttons.append([InlineKeyboardButton(text="↩️ Назад", callback_data="menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)
