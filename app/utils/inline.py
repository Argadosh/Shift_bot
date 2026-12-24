from aiogram import Bot, F, Router
from aiogram.types import (
    BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, Message,
)

_LAST_INLINE_MSG: dict[int, int] = {}

async def send_inline(
    bot: Bot,
    chat_id: int,
    user_id: int,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> Message:
    """Удалить предыдущее inline-сообщение и отправить новое."""
    await _delete_last_inline(bot, user_id, chat_id)
    msg = await bot.send_message(chat_id, text, reply_markup=reply_markup)
    _LAST_INLINE_MSG[user_id] = msg.message_id
    return msg

async def _delete_last_inline(bot: Bot, user_id: int, chat_id: int) -> None:
    msg_id = _LAST_INLINE_MSG.pop(user_id, None)
    if msg_id is not None:
        await _delete_message_safe(bot, chat_id, msg_id)

async def _delete_message_safe(bot: Bot, chat_id: int, message_id: int) -> None:
    try:
        await bot.delete_message(chat_id, message_id)
    except Exception:
        pass