"""
Главное меню в ЛС. Обрабатывает callback_data, начинающиеся с "menu:".
"""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.keyboards.menu import *
from app.repository_groups import GroupsRepository
from app.config import now_msk
from app.services.notifications import notify_group_changes

router = Router(name="menu")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)

_LAST_INLINE_MSG: dict[int, int] = {}


async def _delete_last_inline(bot: Bot, user_id: int, chat_id: int) -> None:
    """Удалить предыдущее inline-сообщение (если есть)."""
    msg_id = _LAST_INLINE_MSG.pop(user_id, None)
    if msg_id is not None:
        try:
            await bot.delete_message(chat_id, msg_id)
        except Exception:
            pass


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


def _role(groups_repo: GroupsRepository, user_id: int) -> tuple[bool, bool]:
    is_sa = groups_repo.is_superadmin(user_id)
    is_tl = bool(groups_repo.groups_for_admin(user_id))
    return is_sa, is_tl


@router.message(Command("start"))
async def cmd_start_private(msg: Message, groups_repo: GroupsRepository) -> None:
    is_sa, is_tl = _role(groups_repo, msg.from_user.id)
    await msg.answer(
        "Выберите действие:",
        reply_markup=main_reply_menu(is_sa, is_tl),
    )

@router.message(F.text == "📊 Отчёт")
async def reply_employee_report(msg: Message) -> None:
    await msg.answer("Отчёт: (в разработке)")


@router.message(F.text == "⏳ Висящие долёты")
async def reply_pending(msg: Message) -> None:
    await msg.answer("Висящие долёты: (в разработке)")


@router.message(F.text == "✏️ Исправить смену")
async def reply_fix(msg: Message) -> None:
    await msg.answer("Исправить смену: (в разработке)")


@router.message(F.text == "📊 Отчёты")
async def reply_reports(msg: Message) -> None:
    await msg.answer("Отчёты: (в разработке)")


@router.message(F.text == "📋 Группы")
async def reply_groups(msg: Message) -> None:
    await msg.answer("Группы: (в разработке)")


@router.message(F.text == "👔 Тимлиды")
async def reply_teamleads(msg: Message) -> None:
    await msg.answer("Тимлиды: (в разработке)")


@router.message(F.text == "👑 Супер-админы")
async def reply_superadmins(msg: Message) -> None:
    await msg.answer("Супер-админы: (в разработке)")


@router.callback_query(F.data == "menu:main")
async def cb_main(cb: CallbackQuery, groups_repo: GroupsRepository, state: FSMContext) -> None:
    await state.clear()
    is_sa, is_tl = _role(groups_repo, cb.from_user.id)
    await cb.message.edit_text("Выберите действие:", reply_markup=main_menu(is_sa, is_tl))
    await cb.answer()


@router.callback_query(F.data == "menu:groups")
async def cb_groups(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await cb.message.edit_text("Группы:", reply_markup=groups_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:teamleads")
async def cb_teamleads(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await cb.message.edit_text("Тимлиды:", reply_markup=teamleads_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:superadmins")
async def cb_superadmins(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await cb.message.edit_text("Супер-админы:", reply_markup=superadmins_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:reports")
async def cb_reports(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    is_sa, is_tl = _role(groups_repo, cb.from_user.id)
    if not (is_sa or is_tl):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await cb.message.edit_text("Отчёты:", reply_markup=reports_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:employee_reports")
async def cb_employee_reports(cb: CallbackQuery) -> None:
    await cb.message.edit_text("Итоги за период:", reply_markup=employee_reports_submenu())
    await cb.answer()

@router.callback_query(F.data == "menu:emp_csv")
async def cb_emp_csv(
    cb: CallbackQuery,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    now = now_msk()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = now

    csv_text = csv_for_employee(
        repo, groups_repo,
        employee_id=cb.from_user.id,
        date_from=start, date_to=end,
    )
    await cb.message.answer_document(
        BufferedInputFile(
            csv_text.encode("utf-8"),
            filename=f"my_report_{now:%Y%m}.csv",
        )
    )
    await cb.answer("Файл отправлен.")

from aiogram.fsm.state import State, StatesGroup
from decimal import Decimal

from app.keyboards.menu import (
    main_menu, groups_submenu, teamleads_submenu,
    superadmins_submenu, reports_submenu, employee_reports_submenu,
    cancel_kb,
)

class GroupFSM(StatesGroup):
    rename = State()
    percent = State()


# ---------------------------------------------------------------- список групп

@router.callback_query(F.data == "menu:groups_list")
async def cb_groups_list(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return

    groups = [g for g in groups_repo.list_all() if not g.rejected]
    if not groups:
        await cb.message.edit_text("Групп нет.", reply_markup=groups_submenu())
        await cb.answer()
        return

    lines = ["📋 <b>Список групп:</b>\n"]
    for g in groups:
        admins = groups_repo.list_group_admins(g.id)
        if admins:
            names = []
            for a in admins:
                u = groups_repo.get_user(a.user_id)
                names.append(f"@{u.username}" if u and u.username else str(a.user_id))
            tl = ", ".join(names)
        else:
            tl = "[Пусто]"
        lines.append(f"• <b>{g.name or g.chat_id}</b> — {tl} ({g.percent}%)")

    await cb.message.edit_text("\n".join(lines), reply_markup=groups_submenu())
    await cb.answer()


# ---------------------------------------------------------------- поменять имя

@router.callback_query(F.data == "menu:groups_rename")
async def cb_groups_rename(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.message.edit_text(
        "Введите: <code>старое_имя новое_имя</code>\n"
        "Например: <code>Команда1 КомандаА</code>\n\n"
        "Имя не должно содержать пробелов.",
        reply_markup=None,
    )
    await state.set_state(GroupFSM.rename)
    await cb.answer()


@router.message(GroupFSM.rename, F.text)
async def fsm_rename(
    msg: Message, state: FSMContext, groups_repo: GroupsRepository,
    bot: Bot,
) -> None:
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    parts = msg.text.strip().split(maxsplit=1)
    if len(parts) != 2:
        await msg.answer(
            "❌ Нужно два аргумента: старое имя и новое имя.\n"
            "Пример: <code>Команда1 КомандаА</code>",
            reply_markup=cancel_kb(),
        )
        return

    old_name, new_name = parts[0].strip(), parts[1].strip()

    if " " in new_name:
        await msg.answer(
            "❌ Имя не должно содержать пробелы. Пример: <code>КомандаА</code>",
            reply_markup=cancel_kb(),
        )
        return

    group = groups_repo.get_by_name(old_name)
    if group is None:
        await msg.answer(
            f"❌ Группа «{old_name}» не найдена.",
            reply_markup=cancel_kb(),
        )
        return

    existing = groups_repo.get_by_name(new_name)
    if existing and existing.id != group.id:
        await msg.answer(
            f"❌ Группа «{new_name}» уже существует.",
            reply_markup=cancel_kb(),
        )
        return

    groups_repo.rename_group(group.id, new_name)
    await state.clear()
    await msg.answer(
        f"✅ Группа «{old_name}» переименована в «{new_name}».",
        reply_markup=groups_submenu(),
    )
    await notify_group_changes(
        bot, groups_repo, group,
        f"Имя изменено: «{old_name}» → «{new_name}»",
        msg.from_user.id,
    )


# ---------------------------------------------------------------- поменять процент

@router.callback_query(F.data == "menu:groups_percent")
async def cb_groups_percent(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.message.edit_text(
        "Введите: <code>имя_группы процент дата</code>\n"
        "Например: <code>Команда1 25 20.12.2026</code>\n\n"
        "Процент — целое число 0–100.\n"
        "Дата — в формате ДД.ММ.ГГГГ (МСК). Процент применится с 00:00 этой даты.",
        reply_markup=None,
    )
    await state.set_state(GroupFSM.percent)
    await cb.answer()


@router.message(GroupFSM.percent, F.text)
async def fsm_percent(
    msg: Message, state: FSMContext, groups_repo: GroupsRepository, bot: Bot
) -> None:
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    parts = msg.text.strip().split()
    if len(parts) != 3:
        await msg.answer(
            "❌ Нужно три аргумента: имя, процент, дата.\n"
            "Пример: <code>Команда1 25 20.12.2026</code>",
            reply_markup=cancel_kb(),
        )
        return

    name, percent_str, date_str = parts[0].strip(), parts[1].strip(), parts[2].strip()

    try:
        percent = int(percent_str)
    except ValueError:
        await msg.answer("❌ Процент должен быть числом.", reply_markup=cancel_kb())
        return

    if not (0 <= percent <= 100):
        await msg.answer("❌ Процент от 0 до 100.", reply_markup=cancel_kb())
        return

    try:
        from datetime import datetime as _dt
        date = _dt.strptime(date_str, "%d.%m.%Y")
    except ValueError:
        await msg.answer(
            "❌ Неверный формат даты. Пример: <code>20.12.2026</code>",
            reply_markup=cancel_kb(),
        )
        return

    group = groups_repo.get_by_name(name)
    if group is None:
        await msg.answer(f"❌ Группа «{name}» не найдена.", reply_markup=cancel_kb())
        return

    groups_repo.set_next_percent(group.id, percent, date)
    await state.clear()
    await msg.answer(
        f"✅ С {date:%d.%m.%Y} 00:00 (МСК) процент для «{group.name}» будет {percent}%.",
        reply_markup=groups_submenu(),
    )
    await notify_group_changes(
        bot, groups_repo, group,
        f"Процент изменён на {percent}% с {date:%d.%m.%Y}",
        msg.from_user.id,
    )

# ---------------------------------------------------------------- тимлиды

class TeamleadFSM(StatesGroup):
    add = State()
    remove = State()


@router.callback_query(F.data == "menu:tl_list")
async def cb_tl_list(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return

    # Собираем всех тимлидов по группам
    pairs: list[tuple[str, str]] = []
    for g in groups_repo.list_all():
        for a in groups_repo.list_group_admins(g.id):
            u = groups_repo.get_user(a.user_id)
            uname = f"@{u.username}" if u and u.username else str(a.user_id)
            pairs.append((uname, g.name or str(g.chat_id)))

    if not pairs:
        await cb.message.edit_text("Тимлидов нет.", reply_markup=teamleads_submenu())
        await cb.answer()
        return

    pairs.sort(key=lambda x: x[0])  # сортировка по @username

    lines = ["👔 <b>Список тимлидов:</b>\n"]
    for uname, gname in pairs:
        lines.append(f"{uname} — {gname}")

    await cb.message.edit_text("\n".join(lines), reply_markup=teamleads_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:tl_add")
async def cb_tl_add(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.message.edit_text(
        "Введите: <code>название_группы @username</code>\n"
        "Например: <code>Команда1 @ivan</code>\n\n"
        "Пользователь должен быть зарегистрирован (написать боту любое сообщение).",
        reply_markup=None,
    )
    await state.set_state(TeamleadFSM.add)
    await cb.answer()


@router.message(TeamleadFSM.add, F.text)
async def fsm_tl_add(
    msg: Message, state: FSMContext, groups_repo: GroupsRepository, bot: Bot
) -> None:
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    parts = msg.text.strip().split(maxsplit=1)
    if len(parts) != 2:
        await msg.answer(
            "❌ Нужно два аргумента: группа и @username.\n"
            "Пример: <code>Команда1 @ivan</code>",
            reply_markup=cancel_kb(),
        )
        return

    group_name, username = parts[0].strip(), parts[1].strip().lstrip("@")

    group = groups_repo.get_by_name(group_name)
    if group is None:
        await msg.answer(f"❌ Группа «{group_name}» не найдена.", reply_markup=cancel_kb())
        return

    user = groups_repo.get_user_by_username(username)
    if user is None:
        await msg.answer(
            f"❌ Пользователь @{username} не найден.\n"
            f"Попросите его написать боту любое сообщение.",
            reply_markup=cancel_kb(),
        )
        return

    groups_repo.add_group_admin(group.id, user_id=user.user_id, added_by=msg.from_user.id)
    await state.clear()
    await msg.answer(
        f"✅ @{username} назначен тимлидом группы «{group.name}».",
        reply_markup=teamleads_submenu(),
    )

    await notify_group_changes(
        bot, groups_repo, group,
        f"Тимлид назначен: @{username}",
        msg.from_user.id,
    )


@router.callback_query(F.data == "menu:tl_remove")
async def cb_tl_remove(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.message.edit_text(
        "Введите: <code>название_группы @username</code>\n"
        "Например: <code>Команда1 @ivan</code>",
        reply_markup=None,
    )
    await state.set_state(TeamleadFSM.remove)
    await cb.answer()


@router.message(TeamleadFSM.remove, F.text)
async def fsm_tl_remove(
    msg: Message, state: FSMContext, groups_repo: GroupsRepository, bot: Bot
) -> None:
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    parts = msg.text.strip().split(maxsplit=1)
    if len(parts) != 2:
        await msg.answer(
            "❌ Нужно два аргумента: группа и @username.\n"
            "Пример: <code>Команда1 @ivan</code>",
            reply_markup=cancel_kb(),
        )
        return

    group_name, username = parts[0].strip(), parts[1].strip().lstrip("@")

    group = groups_repo.get_by_name(group_name)
    if group is None:
        await msg.answer(f"❌ Группа «{group_name}» не найдена.", reply_markup=cancel_kb())
        return

    user = groups_repo.get_user_by_username(username)
    if user is None:
        await msg.answer(f"❌ Пользователь @{username} не найден.", reply_markup=cancel_kb())
        return

    if groups_repo.remove_group_admin(group.id, user.user_id):
        await msg.answer(
            f"✅ @{username} больше не тимлид группы «{group.name}».",
            reply_markup=teamleads_submenu(),
        )
    else:
        await msg.answer(
            f"@{username} не был тимлидом в этой группе.",
            reply_markup=teamleads_submenu(),
        )
    await state.clear()

    await notify_group_changes(
        bot, groups_repo, group,
        f"Тимлид снят: @{username}",
        msg.from_user.id,
    )


# ---------------------------------------------------------------- супер-админы

class SuperadminFSM(StatesGroup):
    add = State()
    remove = State()


@router.callback_query(F.data == "menu:sa_list")
async def cb_sa_list(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return

    admins = groups_repo.list_superadmins()
    if not admins:
        await cb.message.edit_text("Супер-админов нет.", reply_markup=superadmins_submenu())
        await cb.answer()
        return

    lines = ["👑 <b>Супер-админы:</b>\n"]
    for sa in admins:
        u = groups_repo.get_user(sa.user_id)
        uname = f"@{u.username}" if u and u.username else str(sa.user_id)
        lines.append(f"• {uname}")

    await cb.message.edit_text("\n".join(lines), reply_markup=superadmins_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:sa_add")
async def cb_sa_add(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.message.edit_text(
        "Введите <b>@username</b> пользователя, которого хотите назначить супер-админом.\n"
        "Например: <code>@ivan</code>",
        reply_markup=None,
    )
    await state.set_state(SuperadminFSM.add)
    await cb.answer()


@router.message(SuperadminFSM.add, F.text)
async def fsm_sa_add(
    msg: Message, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    username = msg.text.strip().lstrip("@")
    user = groups_repo.get_user_by_username(username)
    if user is None:
        await msg.answer(
            f"❌ Пользователь @{username} не найден.\n"
            f"Попросите его написать боту любое сообщение.",
            reply_markup=cancel_kb(),
        )
        return

    groups_repo.add_superadmin(user.user_id, added_by=msg.from_user.id)
    await state.clear()
    await msg.answer(
        f"✅ @{username} назначен супер-админом.",
        reply_markup=superadmins_submenu(),
    )


@router.callback_query(F.data == "menu:sa_remove")
async def cb_sa_remove(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.message.edit_text(
        "Введите <b>@username</b> супер-админа, которого хотите снять.\n"
        "Например: <code>@ivan</code>",
        reply_markup=None,
    )
    await state.set_state(SuperadminFSM.remove)
    await cb.answer()


@router.message(SuperadminFSM.remove, F.text)
async def fsm_sa_remove(
    msg: Message, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    username = msg.text.strip().lstrip("@")
    user = groups_repo.get_user_by_username(username)
    if user is None:
        await msg.answer(f"❌ Пользователь @{username} не найден.", reply_markup=cancel_kb())
        return

    if groups_repo.remove_superadmin(user.user_id):
        await msg.answer(
            f"✅ @{username} больше не супер-админ.",
            reply_markup=superadmins_submenu(),
        )
    else:
        await msg.answer(
            f"@{username} не был супер-админом.",
            reply_markup=superadmins_submenu(),
        )
    await state.clear()

from datetime import datetime
from calendar import monthrange
from app.services.reports import csv_for_employee, csv_for_group, csv_for_teamlead, csv_for_all
from app.repository_sqlite import SQLiteRepository
from aiogram.types import (
    BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, Message,
)


def _month_bounds() -> tuple[datetime, datetime]:
    now = now_msk()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0), now


# ---------------------------------------------------------------- отчёты: супер-админ / тимлид

@router.callback_query(F.data == "menu:reports_all")
async def cb_reports_all(
    cb: CallbackQuery,
    groups_repo: GroupsRepository,
    repo: SQLiteRepository,
) -> None:
    user_id = cb.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    is_tl = groups_repo.groups_for_admin(user_id)

    if not (is_sa or is_tl):
        await cb.answer("Нет прав.", show_alert=True)
        return

    start, end = _month_bounds()

    if is_sa:
        csv_text = csv_for_all(repo, groups_repo, date_from=start, date_to=end)
        filename = f"all_groups_{now_msk():%Y%m}.csv"
    else:
        group_ids = [g.id for g in is_tl]
        csv_text = csv_for_teamlead(
            repo, groups_repo,
            group_ids=group_ids,
            date_from=start, date_to=end,
        )
        filename = f"my_groups_{now_msk():%Y%m}.csv"

    await cb.message.answer_document(
        BufferedInputFile(csv_text.encode("utf-8"), filename=filename)
    )
    await cb.answer("Файл отправлен.")


@router.callback_query(F.data == "menu:reports_group")
async def cb_reports_group(
    cb: CallbackQuery, groups_repo: GroupsRepository,
) -> None:
    is_sa = groups_repo.is_superadmin(cb.from_user.id)
    my_groups = groups_repo.groups_for_admin(cb.from_user.id)

    if is_sa:
        groups = groups_repo.list_all()
    elif my_groups:
        groups = my_groups
    else:
        await cb.answer("Нет прав.", show_alert=True)
        return

    if not groups:
        await cb.message.edit_text("Групп нет.", reply_markup=reports_submenu())
        await cb.answer()
        return

    buttons = [
        [InlineKeyboardButton(
            text=f"{g.name or g.chat_id}",
            callback_data=f"menu:reports_group:{g.id}",
        )]
        for g in groups
    ]
    buttons.append([InlineKeyboardButton(text="⬅ Назад", callback_data="menu:reports")])
    await cb.message.edit_text(
        "Выберите группу для отчёта:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("menu:reports_group:"))
async def cb_reports_group_export(
    cb: CallbackQuery, groups_repo: GroupsRepository, repo: SQLiteRepository,
) -> None:
    group_id = int(cb.data.split(":", 2)[2])
    user_id = cb.from_user.id

    is_sa = groups_repo.is_superadmin(user_id)
    is_tl = groups_repo.is_group_admin(group_id, user_id)
    if not (is_sa or is_tl):
        await cb.answer("Нет прав.", show_alert=True)
        return

    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    start, end = _month_bounds()
    csv_text = csv_for_group(
        repo, groups_repo,
        group_id=group_id,
        date_from=start, date_to=end,
    )
    filename = f"{group.name or group.chat_id}_{now_msk():%Y%m}.csv"
    await cb.message.answer_document(
        BufferedInputFile(csv_text.encode("utf-8"), filename=filename)
    )
    await cb.answer("Файл отправлен.")


# ---------------------------------------------------------------- отчёты: сотрудник

@router.callback_query(F.data == "menu:emp_day")
async def cb_emp_day(
    cb: CallbackQuery, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    from app.handlers.period import _day_bounds, _render_period
    start, end = _day_bounds()
    await _render_period(cb.message, start, end, repo, groups_repo, "день")
    await cb.answer()


@router.callback_query(F.data == "menu:emp_month")
async def cb_emp_month(
    cb: CallbackQuery, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    from app.handlers.period import _month_bounds as _period_month_bounds, _render_period
    start, end = _period_month_bounds()
    await _render_period(cb.message, start, end, repo, groups_repo, "месяц")
    await cb.answer()


@router.callback_query(F.data == "menu:emp_period")
async def cb_emp_period(
    cb: CallbackQuery, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    from app.handlers.period import _half_month_bounds, _render_period
    start, end = _half_month_bounds()
    await _render_period(cb.message, start, end, repo, groups_repo, "полумесяц")
    await cb.answer()


@router.callback_query(F.data == "menu:emp_custom")
async def cb_emp_custom(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.message.edit_text(
        "Введите период в формате:\n"
        "<code>ДД.ММ.ГГГГ ДД.ММ.ГГГГ</code>\n"
        "Например: <code>12.12.2026 16.12.2026</code>\n\n"
        "Для сотрудников — только в пределах текущего месяца.",
        reply_markup=None,
    )
    await state.set_state(CustomPeriodFSM.waiting)
    await cb.answer()


class CustomPeriodFSM(StatesGroup):
    waiting = State()


@router.message(CustomPeriodFSM.waiting, F.text)
async def fsm_custom_period(
    msg: Message, state: FSMContext, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    from app.handlers.period import _render_period

    parts = msg.text.strip().split()
    if len(parts) != 2:
        await msg.answer(
            "❌ Нужно две даты через пробел. Пример: <code>12.12.2026 16.12.2026</code>",
            reply_markup=cancel_kb(),
        )
        return

    try:
        start = datetime.strptime(parts[0], "%d.%m.%Y")
        end = datetime.strptime(parts[1], "%d.%m.%Y").replace(hour=23, minute=59, second=59)
    except ValueError:
        await msg.answer(
            "❌ Неверный формат даты. Пример: <code>12.12.2026 16.12.2026</code>",
            reply_markup=cancel_kb(),
        )
        return

    if start > end:
        await msg.answer("❌ Дата начала позже даты конца.", reply_markup=cancel_kb())
        return

    # Проверка границ — только для сотрудников
    user_id = msg.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    is_tl = bool(groups_repo.groups_for_admin(user_id))

    if not (is_sa or is_tl):
        now = now_msk()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        last_day = monthrange(now.year, now.month)[1]
        month_end = now.replace(day=last_day, hour=23, minute=59, second=59, microsecond=0)
        if start < month_start or end > month_end:
            await msg.answer(
                "❌ Даты должны быть в пределах текущего месяца.\n"
                f"Допустимый период: {month_start:%d.%m.%Y} — {month_end:%d.%m.%Y}",
                reply_markup=cancel_kb(),
            )
            return

    await state.clear()
    await _render_period(msg, start, end, repo, groups_repo, "кастомный период")

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


@router.callback_query(F.data == "menu:pending")
async def cb_pending(
    cb: CallbackQuery,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    user_id = cb.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    if is_sa:
        groups = groups_repo.list_all()
    elif my_groups:
        groups = my_groups
    else:
        await cb.answer("Нет прав.", show_alert=True)
        return

    found = []
    for g in groups:
        pending = repo.pending_dolets_for_group(g.id)
        for d in pending:
            found.append((g, d))

    if not found:
        await cb.message.edit_text(
            "✅ Нет висящих долётов.",
            reply_markup=pending_back_kb(),
        )
        await cb.answer()
        return

    lines = ["⏳ <b>Висящие долёты:</b>\n"]
    buttons = []

    for g, d in found:
        from_u = groups_repo.get_user(d.from_user_id)
        to_u = groups_repo.get_user(d.to_user_id)
        from_name = f"@{from_u.username}" if from_u and from_u.username else str(d.from_user_id)
        to_name = f"@{to_u.username}" if to_u and to_u.username else str(d.to_user_id)

        date_str = d.dolet_date.strftime("%d.%m.%Y %H:%M") if d.dolet_date else "—"

        lines.append(
            f"#{d.id} | {g.name} | {from_name} → {to_name} | "
            f"${d.amount:,.2f} | {date_str}"
        )
        buttons.append([
            InlineKeyboardButton(
                text=f"✅ #{d.id} ({g.name})",
                callback_data=f"approve_dolet:{d.id}",
            ),
            InlineKeyboardButton(
                text=f"❌ #{d.id}",
                callback_data=f"reject_dolet:{d.id}",
            ),
        ])

    buttons.append([InlineKeyboardButton(text="⬅ Назад", callback_data="menu:main")])

    await cb.message.edit_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await cb.answer()


def pending_back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:main"),
    ]])

from datetime import timedelta
from decimal import Decimal
from app.models import ShiftStatus
from app.services.shifts import calc_own


class FixShiftFSM(StatesGroup):
    waiting_data = State()


@router.callback_query(F.data == "menu:fix")
async def cb_fix(
    cb: CallbackQuery,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    user_id = cb.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    if not (is_sa or my_groups):
        await cb.answer("Нет прав.", show_alert=True)
        return

    # Смены за последние 7 дней
    since = now_msk() - timedelta(days=7)
    all_shifts = repo.all_shifts()
    shifts = [
        s for s in all_shifts
        if s.start_at >= since
        and (is_sa or s.group_id in [g.id for g in my_groups])
    ]

    if not shifts:
        await cb.message.edit_text(
            "Нет смен за последние 7 дней.",
            reply_markup=cancel_kb(),
        )
        await cb.answer()
        return

    shifts.sort(key=lambda s: s.start_at, reverse=True)

    lines = ["📋 <b>Смены за последние 7 дней:</b>\n"]
    for s in shifts:
        group = groups_repo.get_by_id(s.group_id)
        account = groups_repo.get_account_by_id(s.account_id)
        user = groups_repo.get_user(s.employee_id)
        uname = f"@{user.username}" if user and user.username else str(s.employee_id)
        status = "🟢" if s.status == ShiftStatus.OPEN else "⚪"
        lines.append(
            f"{status} #{s.id} | {s.start_at:%d.%m %H:%M} | "
            f"{group.name if group else '?'} | "
            f"{account.name if account else '?'} | {uname}"
        )

    lines.append(
        "\nВведите 9 значений:\n"
        "<code>ID|Касса при открытии|Касса при закрытии|Сумма от подписок при открытии|Сумма от подписок при закрытии|"
        "Доход от рефералов при открытии|Доход от рефералов при закрытии|Доход от стримов при открытии|Доход от стримов при закрытии</code>\n"
        "Например: <code>5 200.00 343.80 2.80 3.80 0 0 0 0</code>"
    )

    await cb.message.edit_text("\n".join(lines), reply_markup=cancel_kb())
    await state.set_state(FixShiftFSM.waiting_data)
    await cb.answer()

def fix_back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:main"),
    ]])

@router.message(FixShiftFSM.waiting_data, F.text)
async def fsm_fix_shift_data(
    msg: Message,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    user_id = msg.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    parts = msg.text.strip().split()
    if len(parts) != 9:
        await msg.answer(
            "❌ Нужно 9 значений: <code>ID|Касса при открытии|Касса при закрытии|Сумма от подписок при открытии|Сумма от подписок при закрытии|"
            "Доход от рефералов при открытии|Доход от рефералов при закрытии|Доход от стримов при открытии|Доход от стримов при закрытии</code>\n"
            "Пример: <code>5 200.00 343.80 2.80 3.80 0 0 0 0</code>",
            reply_markup=cancel_kb(),
        )
        return

    try:
        shift_id = int(parts[0])
        vals = [Decimal(p.replace(",", ".")) for p in parts[1:]]
    except Exception:
        await msg.answer(
            "❌ Не удалось распарсить. Пример: <code>5 200.00 343.80 2.80 3.80 0 0 0 0</code>",
            reply_markup=cancel_kb(),
        )
        return

    shift = repo.get_shift(shift_id)
    if shift is None:
        await msg.answer(f"❌ Смена #{shift_id} не найдена.", reply_markup=cancel_kb())
        return

    if not is_sa and shift.group_id not in [g.id for g in my_groups]:
        await msg.answer("❌ Нет прав на эту смену.", reply_markup=cancel_kb())
        return

    start_net, end_net, start_subs, end_subs, start_refs, end_refs, start_streams, end_streams = vals

    shift.start_net = start_net
    shift.end_net = end_net
    shift.start_subs_net = start_subs
    shift.end_subs_net = end_subs
    shift.start_refs_net = start_refs
    shift.end_refs_net = end_refs
    shift.start_streams_net = start_streams
    shift.end_streams_net = end_streams
    shift.edited_by = msg.from_user.id
    shift.edited_at = now_msk()

    repo.update_shift(shift)
    await state.clear()

    own = calc_own(shift)
    await msg.answer(
        f"✅ Смена #{shift.id} обновлена.",
        reply_markup=main_menu(is_sa, bool(my_groups)),
    )