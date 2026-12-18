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

router = Router(name="superadmin")
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _is_superadmin(groups_repo: GroupsRepository, user_id: int) -> bool:
    return groups_repo.is_superadmin(user_id)


# ---------------------------------------------------------------- FSM

class ApproveGroup(StatesGroup):
    waiting_name = State()
    waiting_percent = State()


class AssignRole(StatesGroup):
    waiting_username = State()
    waiting_group_name = State()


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

    groups_repo.approve(group_id, name, admin_tg_id=msg.from_user.id, percent=percent)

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


# ---------------------------------------------------------------- /rename_group

@router.message(Command("rename_group"))
async def cmd_rename_group(
    msg: Message, command: CommandObject, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    if not command.args:
        await msg.answer("Использование: /rename_group &lt;старое_имя&gt; &lt;новое_имя&gt;")
        return

    parts = command.args.split(maxsplit=1)
    if len(parts) != 2:
        await msg.answer("Нужно два аргумента: старое имя и новое имя.")
        return

    old_name, new_name = parts[0].strip(), parts[1].strip()
    group = groups_repo.get_by_name(old_name)
    if group is None:
        await msg.answer(f"Группа «{old_name}» не найдена.")
        return

    if " " in new_name:
        await msg.answer("❌ Имя группы не должно содержать пробелы. Используйте, например: Команда1 или Команда_1")
        return

    existing = groups_repo.get_by_name(new_name)
    if existing and existing.id != group.id:
        await msg.answer(f"Группа с именем «{new_name}» уже существует.")
        return

    groups_repo.rename_group(group.id, new_name)
    await msg.answer(f"✅ Группа «{old_name}» переименована в «{new_name}».")


# ---------------------------------------------------------------- /set_percent

@router.message(Command("set_percent"))
async def cmd_set_percent(
    msg: Message, command: CommandObject, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    if not command.args:
        await msg.answer("Использование: /set_percent &lt;название_группы&gt; &lt;процент&gt;")
        return

    parts = command.args.split(maxsplit=1)
    if len(parts) != 2:
        await msg.answer("Нужно два аргумента: название группы и процент.")
        return

    group_name, percent_str = parts[0].strip(), parts[1].strip()

    try:
        percent = int(percent_str)
    except ValueError:
        await msg.answer("Процент должен быть числом.")
        return

    if not (0 <= percent <= 100):
        await msg.answer("Процент должен быть от 0 до 100.")
        return

    group = groups_repo.get_by_name(group_name)
    if group is None:
        await msg.answer(f"Группа «{group_name}» не найдена.")
        return

    groups_repo.set_percent(group.id, percent)
    await msg.answer(f"✅ Процент для «{group.name}» теперь {percent}%.")


# ---------------------------------------------------------------- /add_teamlead

@router.message(Command("add_teamlead"))
async def cmd_add_teamlead(
    msg: Message, command: CommandObject, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    if not command.args:
        await msg.answer("Использование: /add_teamlead &lt;название_группы&gt; &lt;@username&gt;")
        return

    parts = command.args.split(maxsplit=1)
    if len(parts) != 2:
        await msg.answer("Нужно два аргумента: название группы и @username.")
        return

    group_name, username = parts[0].strip(), parts[1].strip().lstrip("@")

    group = groups_repo.get_by_name(group_name)
    if group is None:
        await msg.answer(f"Группа «{group_name}» не найдена.")
        return

    user = groups_repo.get_user_by_username(username)
    if user is None:
        await msg.answer(
            f"❌ Пользователь @{username} не найден.\n"
            f"Попросите его написать боту любое сообщение."
        )
        return

    groups_repo.add_group_admin(group.id, user_id=user.user_id, added_by=msg.from_user.id)
    await msg.answer(f"✅ @{username} назначен тимлидом группы «{group.name}».")


# ---------------------------------------------------------------- /remove_teamlead

@router.message(Command("remove_teamlead"))
async def cmd_remove_teamlead(
    msg: Message, command: CommandObject, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    if not command.args:
        await msg.answer("Использование: /remove_teamlead &lt;название_группы&gt; &lt;@username&gt;")
        return

    parts = command.args.split(maxsplit=1)
    if len(parts) != 2:
        await msg.answer("Нужно два аргумента: название группы и @username.")
        return

    group_name, username = parts[0].strip(), parts[1].strip().lstrip("@")

    group = groups_repo.get_by_name(group_name)
    if group is None:
        await msg.answer(f"Группа «{group_name}» не найдена.")
        return

    user = groups_repo.get_user_by_username(username)
    if user is None:
        await msg.answer(f"Пользователь @{username} не найден.")
        return

    if groups_repo.remove_group_admin(group.id, user.user_id):
        await msg.answer(f"✅ @{username} больше не тимлид группы «{group.name}».")
    else:
        await msg.answer(f"@{username} не был тимлидом в этой группе.")


# ---------------------------------------------------------------- /add_superadmin

@router.message(Command("add_superadmin"))
async def cmd_add_superadmin(
    msg: Message, command: CommandObject, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    if not command.args:
        await msg.answer("Использование: /add_superadmin &lt;@username&gt;")
        return

    username = command.args.strip().lstrip("@")
    user = groups_repo.get_user_by_username(username)
    if user is None:
        await msg.answer(f"❌ Пользователь @{username} не найден.")
        return

    groups_repo.add_superadmin(user.user_id, added_by=msg.from_user.id)
    await msg.answer(f"✅ @{username} назначен супер-админом.")


# ---------------------------------------------------------------- /remove_superadmin

@router.message(Command("remove_superadmin"))
async def cmd_remove_superadmin(
    msg: Message, command: CommandObject, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    if not command.args:
        await msg.answer("Использование: /remove_superadmin &lt;@username&gt;")
        return

    username = command.args.strip().lstrip("@")
    user = groups_repo.get_user_by_username(username)
    if user is None:
        await msg.answer(f"Пользователь @{username} не найден.")
        return

    if groups_repo.remove_superadmin(user.user_id):
        await msg.answer(f"✅ @{username} больше не супер-админ.")
    else:
        await msg.answer(f"@{username} не был супер-админом.")


# ---------------------------------------------------------------- /admin

@router.message(Command("admin"))
async def cmd_admin(msg: Message, groups_repo: GroupsRepository) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        await msg.answer("Нет прав.")
        return

    await msg.answer(
        "🛠 <b>Панель супер-админа</b>\n\n"
        "/groups — список групп\n"
        "/rename_group &lt;старое&gt; &lt;новое&gt;\n"
        "/set_percent &lt;группа&gt; &lt;процент&gt;\n"
        "/add_teamlead &lt;группа&gt; &lt;@username&gt;\n"
        "/remove_teamlead &lt;группа&gt; &lt;@username&gt;\n"
        "/add_superadmin &lt;@username&gt;\n"
        "/remove_superadmin &lt;@username&gt;\n"
        "/export — выгрузить CSV"
    )


# ---------------------------------------------------------------- /groups

@router.message(Command("groups"))
async def cmd_groups(msg: Message, groups_repo: GroupsRepository) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    groups = groups_repo.list_all()
    if not groups:
        await msg.answer("Групп нет.")
        return

    lines = ["📋 <b>Все группы:</b>\n"]
    for g in groups:
        status = "✅" if g.is_verified else "⏳"
        lines.append(
            f"{status} <code>{g.chat_id}</code> — {g.name or '(без имени)'} "
            f"({g.percent}%)"
        )
    await msg.answer("\n".join(lines))