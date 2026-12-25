from __future__ import annotations
from typing import Any, Callable, Awaitable

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject

REPLY_BUTTONS = {
    "📋 Группы", "👔 Тимлиды", "👑 Супер-админы", "📊 Отчёты",
    "⏳ Висящие долёты", "✏️ Исправить смену",
    "За день", "За период", "За месяц", "Кастомная дата",
}


class ReplyFSMMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message) and event.text in REPLY_BUTTONS:
            print(f"[ReplyFSM] text={event.text!r} in_buttons={event.text in REPLY_BUTTONS}")
            state = data.get("state")
            if state is not None:
                await state.clear()
        return await handler(event, data)