"""
Middleware для обновления User в БД при каждом сообщении.

Зачем:
    - Когда сотрудник пишет /dolet @ivan, нам нужно найти user_id
    по username. Middleware гарантирует, что все, кто писал боту,
    есть в таблице users с актуальным username.
"""
from __future__ import annotations

from typing import Any, Callable, Awaitable

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject

from app.repository_groups import GroupsRepository


class UserMiddleware(BaseMiddleware):
    def __init__(self, groups_repo: GroupsRepository) -> None:
        self.groups_repo = groups_repo

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message) and event.from_user:
            print(f"[UserMiddleware] user_id={event.from_user.id} text={event.text!r}")
            u = event.from_user
            # Обновляем/создаём пользователя
            self.groups_repo.upsert_user(
                user_id=u.id,
                username=u.username,      # без @
                full_name=u.full_name or str(u.id),
            )
        return await handler(event, data)