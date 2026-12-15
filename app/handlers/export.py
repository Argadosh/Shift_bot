"""
Хендлер /export — выгрузка CSV по ролям.

    - Сотрудник: /export — выгружает свои смены за текущий месяц.
    - Тимлид: /export — меню выбора группы (только своих), потом CSV.
    - Супер-админ: /export — меню выбора любой группы, потом CSV.

Файл всегда присылается документом (.csv).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from aiogram import Bot, Router, F
from aiogram.filters import Command
from aiogram.types import (
    BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, Message,
)

from app.repository_groups import GroupsRepository
from app.repository_sqlite import SQLiteRepository
from app.services.reports import csv_for_employee, csv_for_group

router = Router(name="export")


def _make_csv_file(content: str, filename: str) -> BufferedInputFile:
    """Обернуть строку CSV в файл для отправки в Telegram."""
    return BufferedInputFile(
        content.encode("utf-8"),
        filename=filename,
    )


def _date_range_this_month() -> tuple[datetime, datetime]:
    now = datetime.utcnow()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = now
    return start, end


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

    # Супер-админ: список всех групп
    if is_sa:
        groups = groups_repo.list_all()
        if not groups:
            await msg.answer("Групп нет.")
            return
        kb = _groups_keyboard(groups, prefix="export_group_sa")
        await msg.answer("Выберите группу для выгрузки:", reply_markup=kb)
        return

    # Тимлид: только его группы
    if my_groups:
        kb = _groups_keyboard(my_groups, prefix="export_group_tl")
        await msg.answer("Выберите группу для выгрузки:", reply_markup=kb)
        return

    # Сотрудник: сразу его CSV
    start, end = _date_range_this_month()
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
            text=f"{g.name or g.chat_id} ({g.percent}%)",
            callback_data=f"{prefix}:{g.id}",
        )]
        for g in groups
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ---------------------------------------------------------------- групповой экспорт

@router.callback_query(F.data.startswith("export_group_"))
async def cb_export_group(
    cb: CallbackQuery,
    groups_repo: GroupsRepository,
    repo: SQLiteRepository,
) -> None:
    # export_group_sa:ID  или  export_group_tl:ID
    prefix, group_id_str = cb.data.split(":")
    group_id = int(group_id_str)

    user_id = cb.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    is_tl = groups_repo.is_group_admin(group_id, user_id)

    # Проверка прав
    if prefix == "export_group_sa" and not is_sa:
        await cb.answer("Нет прав.", show_alert=True)
        return
    if prefix == "export_group_tl" and not is_tl:
        await cb.answer("Нет прав.", show_alert=True)
        return

    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    start, end = _date_range_this_month()
    csv_text = csv_for_group(
        repo, groups_repo,
        group_id=group_id,
        date_from=start, date_to=end,
    )

    filename = f"{group.name or group.chat_id}_{datetime.utcnow():%Y%m}.csv"
    await cb.message.answer_document(_make_csv_file(csv_text, filename))
    await cb.answer("Файл отправлен.")