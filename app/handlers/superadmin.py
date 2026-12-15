"""
Хендлеры для супер-админов.

Что здесь:
    - approve:{group_id}   — верификация группы
    - reject:{group_id}    — отклонение группы (только если pending)
    - /admin               — главное меню
    - /set_percent         — установить процент для группы
    - /add_timlid          — назначить тимлида (через forward или username)
"""
from __future__ import annotations

from aiogram import Bot, Router, F
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from app.repository_groups import GroupsRepository
from app.repository import ShiftError

router = Router(name="superadmin")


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
        "/add_superadmin — назначить супер-админа (forward)\n"
        "/remove_superadmin &lt;user_id&gt; — снять супер-админа\n"
        "/add_timlid — назначить тимлида (forward)\n"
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


# ---------------------------------------------------------------- назначение супер-админа

@router.message(Command("add_superadmin"))
async def cmd_add_superadmin(
    msg: Message, groups_repo: GroupsRepository
) -> None:
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    await msg.answer(
        "Перешлите мне любое сообщение от пользователя, "
        "которого хотите назначить супер-админом."
    )


@router.message(F.forward_from)
async def forward_superadmin(
    msg: Message, groups_repo: GroupsRepository
) -> None:
    # Проверка, что это ответ на команду /add_superadmin
    # (упрощённо — любой forward от супер-админа)
    if not _is_superadmin(groups_repo, msg.from_user.id):
        return

    user = msg.forward_from
    groups_repo.add_superadmin(user.id, added_by=msg.from_user.id)
    await msg.answer(
        f"✅ @{user.username or user.id} назначен супер-админом."
    )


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
        "Перешлите мне любое сообщение от пользователя, которого "
        "хотите назначить тимлидом."
    )
    await state.set_state(AssignTeamlead.waiting_forward)


@router.message(AssignTeamlead.waiting_forward, F.forward_from)
async def forward_teamlead_user(
    msg: Message, state: FSMContext, groups_repo: GroupsRepository
) -> None:
    # Сохраняем user_id и запрашиваем группу
    await state.update_data(timlid_user_id=msg.forward_from.id)
    await state.set_state(AssignTeamlead.waiting_group)

    # Спрашиваем chat_id группы
    await msg.answer(
        "Теперь напишите <b>chat_id</b> группы, где этот пользователь "
        "должен быть тимлидом.\n\n"
        "Например: <code>-1001234567890</code>\n\n"
        "(Список групп: /groups)"
    )


@router.message(AssignTeamlead.waiting_group, F.text)
async def set_teamlead_group(
    msg: Message, state: FSMContext, groups_repo: GroupsRepository
) -> None:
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
    groups_repo.add_group_admin(group.id, user_id=user_id, added_by=msg.from_user.id)

    user = groups_repo.get_user(user_id)
    label = f"@{user.username}" if user and user.username else str(user_id)

    await msg.reply(f"✅ {label} назначен тимлидом группы «{group.name}».")