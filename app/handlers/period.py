from __future__ import annotations

from calendar import monthrange
from datetime import datetime, timedelta
from decimal import Decimal

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from app.models import ShiftStatus
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.services.shifts import calc_own

router = Router(name="period")

from aiogram.enums import ChatType
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _fmt_money(x: Decimal) -> str:
    return f"${x:,.2f}"


def _percent_for(shift, group_percent: int) -> int:
    return shift.percent_used if shift.percent_used is not None else group_percent


def _day_bounds() -> tuple[datetime, datetime]:
    now = datetime.utcnow()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, now


def _month_bounds() -> tuple[datetime, datetime]:
    now = datetime.utcnow()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start, now


def _half_month_bounds() -> tuple[datetime, datetime]:
    now = datetime.utcnow()
    if now.day <= 15:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end = now.replace(day=15, hour=23, minute=59, second=59, microsecond=0)
    else:
        start = now.replace(day=16, hour=0, minute=0, second=0, microsecond=0)
        last_day = monthrange(now.year, now.month)[1]
        end = now.replace(day=last_day, hour=23, minute=59, second=59, microsecond=0)
    return start, end


async def _render_period(
    msg: Message,
    start: datetime,
    end: datetime,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    label: str,
) -> None:
    user_id = msg.from_user.id
    all_shifts = repo.shifts_for_employee(user_id)
    shifts = [
        s for s in all_shifts
        if start <= s.start_at <= end and s.status != ShiftStatus.OPEN
    ]

    if not shifts:
        await msg.answer(f"За период ({label}) закрытых смен нет.")
        return

    # Группируем: группа -> дата -> список смен
    by_group: dict[int, dict[str, list]] = {}
    for s in shifts:
        day_key = s.start_at.strftime("%d.%m.%Y")
        by_group.setdefault(s.group_id, {}).setdefault(day_key, []).append(s)

    lines = [f"Период: {start:%d.%m.%Y} — {end:%d.%m.%Y}", ""]
    grand_total = Decimal("0")

    for group_id, by_day in by_group.items():
        group = groups_repo.get_by_id(group_id)
        if group is None:
            continue

        lines.append(f"Группа: {group.name or group.chat_id}")

        for day_key in sorted(by_day.keys(), key=lambda k: datetime.strptime(k, "%d.%m.%Y")):
            lines.append(day_key)
            for s in by_day[day_key]:
                account = groups_repo.get_account_by_id(s.account_id)
                percent = _percent_for(s, group.percent)

                own = calc_own(s)
                salary = (own * Decimal(percent) / Decimal(100)).quantize(Decimal("0.01"))
                grand_total += salary

                lines.append(
                    f"  Аккаунт: {account.name if account else '?'}: "
                    f"Касса {_fmt_money(own)} — Твои {percent}% = {_fmt_money(salary)}"
                )
            lines.append("")

    lines.append(f"Зарплата за период: {_fmt_money(grand_total)}")
    await msg.answer("\n".join(lines))


@router.message(Command("day"))
async def cmd_day(msg: Message, repo: SQLiteRepository, groups_repo: GroupsRepository) -> None:
    start, end = _day_bounds()
    await _render_period(msg, start, end, repo, groups_repo, "день")


@router.message(Command("month"))
async def cmd_month(msg: Message, repo: SQLiteRepository, groups_repo: GroupsRepository) -> None:
    start, end = _month_bounds()
    await _render_period(msg, start, end, repo, groups_repo, "месяц")


@router.message(Command("period"))
async def cmd_period(msg: Message, repo: SQLiteRepository, groups_repo: GroupsRepository) -> None:
    start, end = _half_month_bounds()
    await _render_period(msg, start, end, repo, groups_repo, "полумесяц")


# ---------------------------------------------------------------- /custom

class CustomPeriod(StatesGroup):
    waiting_dates = State()


@router.message(Command("custom"))
async def cmd_custom(msg: Message, state: FSMContext) -> None:
    await msg.answer(
        "Введите период в формате:\n"
        "<code>ДД.ММ.ГГГГ ДД.ММ.ГГГГ</code>\n"
        "Например: <code>12.12.2026 16.12.2026</code>"
    )
    await state.set_state(CustomPeriod.waiting_dates)


@router.message(CustomPeriod.waiting_dates, F.text)
async def custom_dates(
    msg: Message, state: FSMContext, repo: SQLiteRepository, groups_repo: GroupsRepository
) -> None:
    parts = msg.text.strip().split()
    if len(parts) != 2:
        await msg.reply("Нужно две даты через пробел.")
        return

    try:
        start = datetime.strptime(parts[0], "%d.%m.%Y")
        end = datetime.strptime(parts[1], "%d.%m.%Y").replace(
            hour=23, minute=59, second=59
        )
    except ValueError:
        await msg.reply("Неверный формат даты. Пример: <code>12.12.2026 16.12.2026</code>")
        return

    if start > end:
        await msg.reply("❌ Дата начала не может быть позже даты конца.")
        return

    # Проверка границ месяца — ТОЛЬКО для сотрудников
    user_id = msg.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    is_tl = bool(groups_repo.groups_for_admin(user_id))

    if not (is_sa or is_tl):
        now = datetime.utcnow()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        last_day = monthrange(now.year, now.month)[1]
        month_end = now.replace(day=last_day, hour=23, minute=59, second=59, microsecond=0)

        if start < month_start or end > month_end:
            await msg.reply(
                "❌ Даты должны быть в пределах текущего месяца.\n"
                f"Допустимый период: {month_start:%d.%m.%Y} — {month_end:%d.%m.%Y}"
            )
            return

    await state.clear()
    await _render_period(msg, start, end, repo, groups_repo, "кастомный период")