"""
Точка входа Telegram-бота.

Собирает: bot, dispatcher, роутеры, middleware, репозитории.
Запускает polling.
"""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.config import TELEGRAM_TOKEN, SUPERADMIN_ID
from app.db import init_db
from app.middlewares.group_verify import GroupVerifyMiddleware
from app.middlewares.user import UserMiddleware
from app.middlewares.reply_fsm import ReplyFSMMiddleware
from app.repository_groups import GroupsRepository
from app.repository_sqlite import SQLiteRepository
from app.handlers import group_verify, superadmin, shift, dolet, help as help_handler, period, menu


async def main() -> None:
    logging.basicConfig(level=logging.INFO)

    init_db()

    bot = Bot(
        TELEGRAM_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()

    groups_repo = GroupsRepository()
    shift_repo = SQLiteRepository()

    # Первый супер-админ из .env
    if SUPERADMIN_ID:
        groups_repo.add_superadmin(SUPERADMIN_ID, added_by=None)

    # 2. Middleware — ПОТОМ (используют groups_repo)
    dp.message.middleware(ReplyFSMMiddleware())
    dp.message.middleware(UserMiddleware(groups_repo))
    dp.message.middleware(GroupVerifyMiddleware(groups_repo))

    # 3. Репозитории в data
    dp["groups_repo"] = groups_repo
    dp["repo"] = shift_repo

    dp.include_router(menu.router)
    dp.include_router(help_handler.router)
    dp.include_router(shift.router)
    dp.include_router(dolet.router)
    dp.include_router(period.router)
    dp.include_router(group_verify.router)
    dp.include_router(superadmin.router)

    logging.info("Бот запущен. Ctrl+C для остановки.")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())