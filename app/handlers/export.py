"""
Хендлер /export — выгрузка CSV по ролям.

    - Сотрудник: свои смены за текущий месяц.
    - Тимлид: меню своих групп → CSV по группе за текущий месяц.
    - Супер-админ: меню всех групп → CSV по всем группам за текущий месяц.
"""
from __future__ import annotations

from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import (
    BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, Message,
)

from app.repository_groups import GroupsRepository
from app.repository_sqlite import SQLiteRepository
from app.services.reports import csv_for_employee, csv_for_group, csv_for_all

router = Router(name="export")

from aiogram.enums import ChatType
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _make_csv_file(content: str, filename: str) -> BufferedInputFile:
    return BufferedInputFile(content.encode("utf-8"), filename=filename)


def _month_bounds() -> tuple[datetime, datetime]:
    now = datetime.utcnow()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start, now


@router.message(Command("export"))
async def cmd_export(
    msg: Message,
    bot: Bot,
    groups_repo: GroupsRepository,
    repo: SQLiteRepository,
) -> None:
    user_id = msg.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    # Супер-админ: выбор группы или все сразу
    if is_sa:
        groups = groups_repo.list_all()
        if not groups:
            await msg.answer("Групп нет.")
            return
        kb = _groups_keyboard(groups, prefix="export_sa")
        await msg.answer("Выберите группу или «Все группы»:", reply_markup=kb)
        return

    # Тимлид: только его группы
    if my_groups:
        kb = _groups_keyboard(my_groups, prefix="export_tl")
        await msg.answer("Выберите группу для выгрузки:", reply_markup=kb)
        return

    # Сотрудник: сразу его CSV
    start, end = _month_bounds()
    csv_text = csv_for_employee(
        repo, groups_repo,
        employee_id=user_id,
        date_from=start, date_to=end,
    )
    filename = f"my_report_{datetime.utcnow():%Y%m}.csv"
    await msg.answer_document(_make_csv_file(csv_text, filename))


def _groups_keyboard(groups, prefix: str) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(
            text=f"{g.name or g.chat_id}",
            callback_data=f"{prefix}:{g.id}",
        )]
        for g in groups
    ]
    # Для супер-админа добавляем «все группы»
    if prefix == "export_sa":
        buttons.append([InlineKeyboardButton(
            text="📋 Все группы",
            callback_data="export_sa:all",
        )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data.startswith("export_"))
async def cb_export(
    cb: CallbackQuery,
    groups_repo: GroupsRepository,
    repo: SQLiteRepository,
) -> None:
    prefix, value = cb.data.split(":", 1)
    user_id = cb.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)

    # Проверка прав
    if prefix == "export_sa" and not is_sa:
        await cb.answer("Нет прав.", show_alert=True)
        return
    if prefix == "export_tl":
        group_id = int(value)
        if not groups_repo.is_group_admin(group_id, user_id):
            await cb.answer("Нет прав.", show_alert=True)
            return

    start, end = _month_bounds()

    # Все группы (только супер-админ)
    if prefix == "export_sa" and value == "all":
        csv_text = csv_for_all(repo, groups_repo, date_from=start, date_to=end)
        filename = f"all_groups_{datetime.utcnow():%Y%m}.csv"
        await cb.message.answer_document(_make_csv_file(csv_text, filename))
        await cb.answer("Файл отправлен.")
        return

    group_id = int(value)
    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    csv_text = csv_for_group(
        repo, groups_repo,
        group_id=group_id,
        date_from=start, date_to=end,
    )
    filename = f"{group.name or group.chat_id}_{datetime.utcnow():%Y%m}.csv"
    await cb.message.answer_document(_make_csv_file(csv_text, filename))
    await cb.answer("Файл отправлен.")