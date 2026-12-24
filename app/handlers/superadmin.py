"""
Хендлеры для супер-админов.

Все команды — по названию группы (не по chat_id).
Апрув группы — FSM: имя → процент.
"""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.repository_groups import GroupsRepository
from app.repository import ShiftError
from app.services.notifications import notify_group_changes

router = Router(name="superadmin")
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _is_superadmin(groups_repo: GroupsRepository, user_id: int) -> bool:
    return groups_repo.is_superadmin(user_id)


# ---------------------------------------------------------------- FSM

class ApproveGroup(StatesGroup):
    waiting_data = State()

# ---------------------------------------------------------------- approve / reject

@router.callback_query(F.data.startswith("approve:"))
async def cb_approve(
    cb: CallbackQuery,
    groups_repo: GroupsRepository,
    state: FSMContext,
) -> None:
    if not _is_superadmin(groups_repo, cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return

    group_id = int(cb.data.split(":", 1)[1])
    group = groups_repo.get_by_id(group_id)

    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    if group.is_verified:
        await cb.answer("Уже верифицирована другим администратором.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    await state.update_data(
        group_id=group_id,
        chat_id=group.chat_id,
        prompt_chat_id=cb.message.chat.id,
        prompt_msg_id=cb.message.message_id,
    )
    await state.set_state(ApproveGroup.waiting_data)
    await cb.message.edit_text(
        f"Группа <code>{group.chat_id}</code>.\n"
        f"Введите <b>название</b> и <b>процент</b> через пробел:\n"
        f"Например: <code>Команда1 20</code>"
    )
    await cb.answer()

@router.message(ApproveGroup.waiting_data, F.text)
async def approve_data(
    msg: Message, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    # Удалить сообщение пользователя сразу
    try:
        await msg.delete()
    except Exception:
        pass

    if not _is_superadmin(groups_repo, msg.from_user.id):
        await state.clear()
        return

    parts = msg.text.strip().split()
    if len(parts) != 2:
        await state.clear()
        return

    name = parts[0].strip()
    try:
        percent = int(parts[1].strip())
    except ValueError:
        await state.clear()
        return

    if " " in name or not (0 <= percent <= 100):
        await state.clear()
        return

    existing = groups_repo.get_by_name(name)
    if existing:
        await state.clear()
        return

    data = await state.get_data()
    await state.clear()

    prompt_chat_id = data.get("prompt_chat_id")
    prompt_msg_id = data.get("prompt_msg_id")
    if prompt_chat_id and prompt_msg_id:
        try:
            await bot.delete_message(prompt_chat_id, prompt_msg_id)
        except Exception:
            pass

    group_id = data["group_id"]
    chat_id = data["chat_id"]

    group = groups_repo.get_by_id(group_id)
    if group is None or group.is_verified:
        return

    group = groups_repo.approve(group_id, name, admin_tg_id=msg.from_user.id, percent=percent)
    groups_repo.ensure_default_accounts(group_id)

    await notify_group_changes(
        bot, groups_repo, group,
        f"Группа верифицирована: имя «{name}», процент {percent}%",
        msg.from_user.id,
    )

    try:
        await bot.send_message(
            chat_id,
            f"✅ Группа верифицирована как «{name}». Бот активирован."
        )
    except Exception:
        pass

@router.callback_query(F.data.startswith("reject:"))
async def cb_reject(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:

    if not _is_superadmin(groups_repo, cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return

    group_id = int(cb.data.split(":", 1)[1])
    group = groups_repo.get_by_id(group_id)

    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    if group.is_verified:
        await cb.answer("Нельзя отклонить: группа уже верифицирована.", show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    groups_repo.mark_rejected(group_id)
    try:
        await cb.message.edit_text(f"❌ Заявка от <code>{group.chat_id}</code> отклонена.")
    except Exception:
        await cb.answer("Заявка отклонена.", show_alert=True)

