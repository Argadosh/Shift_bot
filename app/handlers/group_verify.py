"""
Хендлер /start в группе: инициализация верификации.

Логика:
    1. Если группа не в БД — создаём pending-запись,
        уведомляем ВСЕХ супер-админов с кнопкой апрува.
    2. Если группа уже верифицирована — отвечаем «уже работаем».
    3. Если группа в pending — «заявка уже отправлена».
"""
from __future__ import annotations

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.repository_groups import GroupsRepository

router = Router(name="group_verify")


@router.message(Command("start"))
async def cmd_start_in_group(
    msg: Message, bot: Bot, groups_repo: GroupsRepository
) -> None:
    # В личке — приветствие
    if msg.chat.type not in ("group", "supergroup"):
        await msg.answer(
            "Привет! Я бот для учёта смен.\n"
            "Добавьте меня в группу и напишите /start."
        )
        return

    # Только админ группы может инициировать
    member = await bot.get_chat_member(msg.chat.id, msg.from_user.id)
    if member.status not in ("administrator", "creator"):
        await msg.answer(
            "Инициировать верификацию может только администратор группы."
        )
        return

    group = groups_repo.get_by_chat_id(msg.chat.id)

    if group is not None and group.is_verified:
        await msg.answer(
            f"✅ Эта группа уже верифицирована». "
            f"Бот работает.\nПовторная верификация невозможна."
        )
        return

    if group is None:
        group = groups_repo.create_pending(msg.chat.id)

    # Отправляем заявку ВСЕМ супер-админам
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Апрувить", callback_data=f"approve:{group.id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{group.id}"),
    ]])

    admins = groups_repo.list_superadmins()
    if not admins:
        await msg.answer("⚠️ В системе нет супер-админов. Настройте SUPERADMIN_ID в .env.")
        return

    for sa in admins:
        try:
            await bot.send_message(
                sa.user_id,
                f"🆕 Новая группа запросила доступ.\n\n"
                f"Chat ID: <code>{msg.chat.id}</code>\n"
                f"Название: {msg.chat.title}\n"
                f"Инициатор: @{msg.from_user.username or msg.from_user.id}\n\n"
                f"Подтвердить?",
                reply_markup=kb,
            )
        except Exception:
            # Супер-админ мог заблокировать бота — пропускаем
            continue

    await msg.answer(
        "📨 Заявка на верификацию отправлена главному администратору. "
        "Ожидайте подтверждения."
    )