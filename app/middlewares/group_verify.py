"""
Middleware для групповых сообщений.

Проверяет: если группа НЕ верифицирована — пропускает только /start.
Остальное — блокирует и подсказывает, что нужно верифицировать.

Также кладёт в data["group"] объект Group, чтобы хендлеры
не делали лишний запрос к БД.
"""
from __future__ import annotations

from typing import Any, Callable, Awaitable

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject

from app.repository_groups import GroupsRepository


class GroupVerifyMiddleware(BaseMiddleware):
    def __init__(self, groups_repo: GroupsRepository) -> None:
        self.groups_repo = groups_repo

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, Message):
            return await handler(event, data)
        
        # Нас интересуют только группы/супергруппы
        if event.chat.type not in ("group", "supergroup"):
            return await handler(event, data)

        print(f"[GroupVerify] chat_id={event.chat.id} text={event.text!r}")

        group = self.groups_repo.get_by_chat_id(event.chat.id)

        # Нет группы ИЛИ не верифицирована
        if group is None or not group.is_verified:
            text = (event.text or "").strip()
            # /start — единственное, что разрешено в неверифицированной группе
            if text == "/start" or text.startswith("/start "):
                return await handler(event, data)

            if event.chat.type in ("group", "supergroup"):
                # Тихо игнорируем: пользователь не должен получать
                # спам от бота в неверифицированной группе
                return None

        # Группа верифицирована — пусть хендлер работает,
        # data["group"] доступен внутри
        data["group"] = group
        return await handler(event, data)