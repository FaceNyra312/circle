"""Start → subscribe → check → mini app button. Referral counts after the check."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)

from app.config import settings
from app.db import SessionLocal
from app.models import Raffle, User
from app.service import OWNER_ID, channels_of, parse_start, qualify_referral, raffle_closed, upsert_user
from app.tg import subscribed_all

log = logging.getLogger(__name__)


def live_raffle(db) -> Raffle | None:
    from sqlalchemy import select

    return db.scalar(select(Raffle).where(Raffle.status == "live").order_by(Raffle.id.desc()))


def gate_channels(db) -> list[dict]:
    raffle = live_raffle(db)
    if raffle is None or raffle_closed(raffle):
        return []
    return [ch for ch in channels_of(raffle) if ch.get("chat") or ch.get("url")]


def gate_kb(channels: list[dict]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for ch in channels:
        if ch.get("url"):
            rows.append([InlineKeyboardButton(text=f"Подписаться: {ch.get('title') or 'канал'}", url=ch["url"])])
    rows.append([InlineKeyboardButton(text="Проверить подписку", callback_data="gate:check")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def app_kb(start: str | None) -> InlineKeyboardMarkup:
    url = settings.webapp_url.rstrip("/")
    if start:
        url = f"{url}/?startapp={start}"
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="Открыть розыгрыш", web_app=WebAppInfo(url=url))]]
    )


async def channels_ok(user_id: int, channels: list[dict]) -> bool:
    chats = [c["chat"] for c in channels if c.get("chat")]
    if not chats and settings.channel_id:
        chats = [settings.channel_id]
    if not chats:
        return bool(settings.debug and settings.browser_demo)
    checked = await subscribed_all(user_id, chats)
    return checked is True


def remember(tg_user, start: str | None) -> User:
    db = SessionLocal()
    try:
        user = upsert_user(
            db,
            {
                "id": tg_user.id,
                "username": tg_user.username,
                "first_name": tg_user.first_name or "",
                "last_name": tg_user.last_name or "",
                "language_code": tg_user.language_code,
                "is_premium": bool(tg_user.is_premium),
            },
        )
        if start:
            user.pending_start = start
            db.commit()
            db.refresh(user)
        return user
    finally:
        db.close()


async def send_gate(message: Message, channels: list[dict]) -> None:
    names = ", ".join(ch.get("title") or "канал" for ch in channels) or "канал"
    await message.answer(
        f"Чтобы продолжить, подпишитесь на {names}.\nПосле подписки нажмите «Проверить подписку».",
        reply_markup=gate_kb(channels),
    )


def build_dispatcher() -> Dispatcher:
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def start(message: Message, command: CommandObject) -> None:
        if message.from_user is None:
            return
        start_arg = (command.args or "").strip() or None
        if start_arg and not parse_start(start_arg) and not start_arg.startswith("c"):
            start_arg = None
        user = remember(message.from_user, start_arg)
        db = SessionLocal()
        try:
            channels = gate_channels(db)
        finally:
            db.close()
        if message.from_user.id == OWNER_ID or not channels:
            text = (
                "Админка открыта. Создайте розыгрыш в приложении."
                if message.from_user.id == OWNER_ID and not channels
                else "Розыгрыш ещё не открыт. Можно зайти в приложение."
                if not channels
                else "Откройте розыгрыш."
            )
            await message.answer(text, reply_markup=app_kb(user.pending_start or start_arg))
            return
        if user.gate_ok and await channels_ok(user.id, channels):
            await message.answer("Подписка уже есть. Откройте розыгрыш.", reply_markup=app_kb(user.pending_start or start_arg))
            return
        await send_gate(message, channels)

    @dp.callback_query(F.data == "gate:check")
    async def check(query: CallbackQuery) -> None:
        if query.from_user is None or query.message is None:
            return
        db = SessionLocal()
        try:
            channels = gate_channels(db)
            user = db.get(User, query.from_user.id)
            start = user.pending_start if user else ""
        finally:
            db.close()
        if channels and not await channels_ok(query.from_user.id, channels):
            await query.answer("Подписка не найдена", show_alert=True)
            return
        db = SessionLocal()
        try:
            user = db.get(User, query.from_user.id)
            if user is None:
                user = remember(query.from_user, None)
                db = SessionLocal()
                user = db.get(User, query.from_user.id)
            if user:
                user.gate_ok = True
                db.commit()
                raffle = live_raffle(db)
                if raffle is not None:
                    from app.service import bind_referral, entry_of
                    from app.models import Entry

                    bind_referral(db, raffle, user, user.pending_start or None)
                    entry = entry_of(db, raffle.id, user.id)
                    if entry is None:
                        db.add(Entry(raffle_id=raffle.id, user_id=user.id, subscribed=True))
                    else:
                        entry.subscribed = True
                    db.commit()
                    qualify_referral(db, raffle, user)
                start = user.pending_start
        finally:
            db.close()
        await query.answer("Подписка есть")
        await query.message.answer("Готово. Откройте розыгрыш.", reply_markup=app_kb(start or None))

    return dp


async def run_bot() -> None:
    bot = Bot(settings.bot_token)
    dp = build_dispatcher()
    log.info("Circle bot polling")
    await dp.start_polling(bot)


def start_bot_task() -> asyncio.Task | None:
    if not settings.bot_enabled:
        return None
    return asyncio.create_task(run_bot())
