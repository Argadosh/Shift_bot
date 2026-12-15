"""
Хендлеры для супер-админов.

Что здесь:
    - approve:{group_id}   — верификация группы
    - reject:{group_id}    — отклонение группы (только если pending)
    - /admin               — главное меню
    - /set_percent         — установить процент для группы
    - /add_teamlid          — назначить тимлида (через forward или username)
"""
from __future__ import annotations

from aiogram import Bot, Router, F
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from app.repository_groups import GroupsRepository
from app.repository import ShiftError

from aiogram.enums import ChatType
router = Router(name="superadmin")
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _is_superadmin(groups_repo: GroupsRepository, user_id: int) -> bool:
    return groups_repo.is_superadmin(user_id)


# ---------------------------------------------------------------- approve

@router.callback_query(F.data.startswith("approve:"))
async def cb_approve(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return

    group_id = int(cb.data.split(":", 1)[1])
    group = groups_repo.get_by_id(group_id)

    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    # ЗАЩИТА: если уже верифицирована — второй админ опоздал
    if group.is_verified:
        await cb.answer(
            "✅ Уже верифицирована другим администратором.",
            show_alert=True,
        )
        # На всякий случай убираем кнопки
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    # Верифицируем
    default_name = f"Группа {group.chat_id}"
    groups_repo.approve(group_id, default_name,
                        admin_tg_id=cb.from_user.id, percent=20)

    # Уведомляем группу
    try:
        await bot.send_message(
            group.chat_id,
            f"✅ Группа верифицирована. Бот активирован."
        )
    except Exception:
        pass

    # Редактируем сообщение — убираем кнопки
    try:
        await cb.message.edit_text(
            f"✅ Группа <code>{group.chat_id}</code> верифицирована как "
            f"«{default_name}», процент 20%.\n"
            f"Подтвердил: @{cb.from_user.username or cb.from_user.id}"
        )
    except Exception:
        await cb.answer("Группа верифицирована.", show_alert=True)


# ---------------------------------------------------------------- reject

@router.callback_query(F.data.startswith("reject:"))
async def cb_reject(
    cb: CallbackQuery, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return

    group_id = int(cb.data.split(":", 1)[1])
    group = groups_repo.get_by_id(group_id)

    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    # ЗАЩИТА: если уже верифицирована — отклонять нельзя
    if group.is_verified:
        await cb.answer(
            "❌ Нельзя отклонить: группа уже верифицирована другим администратором.",
            show_alert=True,
        )
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    # Безопасно удаляем (пока pending — данных нет)
    from app.db import connect
    with connect() as conn:
        conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))

    try:
        await cb.message.edit_text(
            f"❌ Заявка от <code>{group.chat_id}</code> отклонена.\n"
            f"Отклонил: @{cb.from_user.username or cb.from_user.id}"
        )
    except Exception:
        await cb.answer("Заявка отклонена.", show_alert=True)


# ---------------------------------------------------------------- /admin

@router.message(Command("admin"))
async def cmd_admin(msg: Message, groups_repo: GroupsRepository) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        await msg.answer("Нет прав.")
        return

    text = (
        "🛠 <b>Панель супер-админа</b>\n\n"
        "Доступные команды:\n"
        "/groups — список всех групп\n"
        "/set_percent &lt;chat_id&gt; &lt;percent&gt; — задать процент\n"
        "/add_superadmin  + @username — назначить супер-админа\n"
        "/remove_superadmin &lt;user_id&gt; — снять супер-админа\n"
        "/add_teamlid + @username — назначить тимлида\n"
        "/export — выгрузить CSV по группе\n"
    )
    await msg.answer(text)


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


# ---------------------------------------------------------------- /set_percent

@router.message(Command("set_percent"))
async def cmd_set_percent(
    msg: Message, command: CommandObject, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    if not command.args:
        await msg.answer("Использование: /set_percent &lt;chat_id&gt; &lt;percent&gt;")
        return

    parts = command.args.split()
    if len(parts) != 2:
        await msg.answer("Нужно два аргумента: chat_id и процент.")
        return

    try:
        chat_id = int(parts[0])
        percent = int(parts[1])
    except ValueError:
        await msg.answer("chat_id и процент должны быть числами.")
        return

    if not (0 <= percent <= 100):
        await msg.answer("Процент должен быть от 0 до 100.")
        return

    group = groups_repo.get_by_chat_id(chat_id)
    if group is None:
        await msg.answer(f"Группа с chat_id {chat_id} не найдена.")
        return

    groups_repo.set_percent(group.id, percent)
    await msg.answer(f"✅ Процент для «{group.name}» теперь {percent}%.")


from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

class AssignRole(StatesGroup):
    waiting_username = State()
    waiting_group_chat_id = State()

# ---------------------------------------------------------------- назначение супер-админа

@router.message(Command("add_superadmin"))
async def cmd_add_superadmin(
    msg: Message, groups_repo: GroupsRepository, state: FSMContext
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return
    await msg.answer(
        "Введите <b>@username</b> пользователя, которого хотите назначить супер-админом.\n"
        "Например: <code>@ivan</code>"
    )
    await state.set_state(AssignRole.waiting_username)
    await state.update_data(role="superadmin")


@router.message(AssignRole.waiting_username, F.text)
async def assign_username(
    msg: Message, groups_repo: GroupsRepository, state: FSMContext
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        await state.clear()
        return

    username = msg.text.strip().lstrip("@")
    user = groups_repo.get_user_by_username(username)
    if user is None:
        await msg.answer(
            f"❌ Пользователь @{username} не найден.\n"
            f"Попросите его написать боту любое сообщение и попробуйте снова."
        )
        return

    data = await state.get_data()
    role = data.get("role")

    if role == "superadmin":
        groups_repo.add_superadmin(user.user_id, added_by=msg.from_user.id)
        await state.clear()
        await msg.answer(f"✅ @{username} назначен супер-админом.")
        return

    if role == "teamlead":
        # Запоминаем user_id и просим chat_id группы
        await state.update_data(teamlid_user_id=user.user_id, teamlid_username=username)
        await state.set_state(AssignRole.waiting_group_chat_id)
        await msg.answer(
            f"Пользователь @{username} найден. Теперь напишите <b>chat_id</b> группы.\n"
            f"Например: <code>-1001234567890</code>\n\n"
            f"Список групп: /groups"
        )
        return


# ---------------------------------------------------------------- снятие супер-админа

@router.message(Command("remove_superadmin"))
async def cmd_remove_superadmin(
    msg: Message, command: CommandObject, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    if not command.args:
        await msg.answer("Использование: /remove_superadmin &lt;user_id&gt;")
        return

    try:
        user_id = int(command.args.strip())
    except ValueError:
        await msg.answer("user_id должен быть числом.")
        return

    if groups_repo.remove_superadmin(user_id):
        await msg.answer(f"✅ Пользователь {user_id} больше не супер-админ.")
    else:
        await msg.answer(f"Пользователь {user_id} не найден среди супер-админов.")

# ---------------------------------------------------------------- назначение тимлида

class AssignTeamlead(StatesGroup):
    waiting_forward = State()
    waiting_group = State()


@router.message(Command("add_timlid"))
async def cmd_add_timlid(
    msg: Message, groups_repo: GroupsRepository, state: FSMContext
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return
    await msg.answer(
        "Введите <b>@username</b> пользователя, которого хотите назначить тимлидом.\n"
        "Например: <code>@ivan</code>"
    )
    await state.set_state(AssignRole.waiting_username)
    await state.update_data(role="teamlead")


@router.message(AssignRole.waiting_group_chat_id, F.text)
async def assign_teamlead_group(
    msg: Message, groups_repo: GroupsRepository, state: FSMContext
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        await state.clear()
        return

    try:
        chat_id = int(msg.text.strip())
    except ValueError:
        await msg.reply("chat_id должен быть числом. Попробуйте ещё раз.")
        return

    group = groups_repo.get_by_chat_id(chat_id)
    if group is None:
        await msg.reply("Группа не найдена. Проверьте chat_id.")
        return

    data = await state.get_data()
    await state.clear()

    user_id = data["timlid_user_id"]
    username = data.get("timlid_username", user_id)

    groups_repo.add_group_admin(group.id, user_id=user_id, added_by=msg.from_user.id)
    await msg.reply(f"✅ @{username} назначен тимлидом группы «{group.name}».")