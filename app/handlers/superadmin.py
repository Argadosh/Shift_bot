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
    waiting_name = State()
    waiting_percent = State()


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

    await state.update_data(group_id=group_id, chat_id=group.chat_id)
    await state.set_state(ApproveGroup.waiting_name)
    await cb.message.edit_text(
        f"Группа <code>{group.chat_id}</code>.\n"
        f"Введите <b>название</b> для этой группы:"
    )
    await cb.answer()

@router.message(ApproveGroup.waiting_name, F.text)
async def approve_name(msg: Message, state: FSMContext, groups_repo: GroupsRepository) -> None:
    name = msg.text.strip()

    if " " in name:
        await msg.answer("❌ Имя группы не должно содержать пробелы. Используйте, например: Команда1 или Команда_1")
        return

    existing = groups_repo.get_by_name(name)
    if existing:
        await msg.answer(f"❌ Группа с именем «{name}» уже существует. Введите другое.")
        return

    await state.update_data(name=name)
    await state.set_state(ApproveGroup.waiting_percent)
    await msg.answer(
        f"Имя «{name}» принято. Введите <b>процент</b> (0–100):"
    )

@router.message(ApproveGroup.waiting_percent, F.text)
async def approve_percent(
    msg: Message, bot: Bot, state: FSMContext, groups_repo: GroupsRepository
) -> None:
    try:
        percent = int(msg.text.strip())
    except ValueError:
        await msg.answer("Процент должен быть числом 0–100.")
        return

    if not (0 <= percent <= 100):
        await msg.answer("Процент должен быть от 0 до 100.")
        return

    data = await state.get_data()
    await state.clear()

    group_id = data["group_id"]
    chat_id = data["chat_id"]
    name = data["name"]

    group = groups_repo.approve(group_id, name, admin_tg_id=msg.from_user.id, percent=percent)
    await notify_group_changes(
        bot, groups_repo, group,
        f"Группа верифицирована: имя «{name}», процент {percent}%",
        msg.from_user.id,
    )

    await msg.answer(
        f"✅ Группа «{name}» верифицирована, процент {percent}%."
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

