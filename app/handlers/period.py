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
from app.config import now_msk

router = Router(name="period")

from aiogram.enums import ChatType
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _fmt_money(x: Decimal) -> str:
    return f"${x:,.2f}"


def _percent_for(shift, group_percent: int) -> int:
    return shift.percent_used if shift.percent_used is not None else group_percent


def _day_bounds() -> tuple[datetime, datetime]:
    now = now_msk()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, now


def _month_bounds() -> tuple[datetime, datetime]:
    now = now_msk()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start, now


def _half_month_bounds() -> tuple[datetime, datetime]:
    now = now_msk()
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

        # Долёты сотрудника за период (approved)
    from app.models import DoletStatus
    all_dolets = repo.dolets_for_user(user_id)
    approved_dolets = [
        d for d in all_dolets
        if d.status == DoletStatus.APPROVED
        and d.dolet_date is not None
        and start <= d.dolet_date <= end
    ]

    dolets_out_by_shift: dict[int, Decimal] = {}
    dolets_in_by_shift: dict[int, Decimal] = {}
    for d in approved_dolets:
        if d.from_shift_id is not None:
            dolets_out_by_shift[d.from_shift_id] = (
                dolets_out_by_shift.get(d.from_shift_id, Decimal("0")) + d.amount
            )
        if d.to_shift_id is not None:
                dolets_in_by_shift[d.to_shift_id] = (
                    dolets_in_by_shift.get(d.to_shift_id, Decimal("0")) + d.amount
                )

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
                dolet_out = dolets_out_by_shift.get(s.id, Decimal("0"))
                dolet_in = dolets_in_by_shift.get(s.id, Decimal("0"))

                base = own - dolet_out + dolet_in
                salary = (base * Decimal(percent) / Decimal(100)).quantize(Decimal("0.01"))
                grand_total += salary

                lines.append(
                    f"Аккаунт {account.name if account else '?'} "
                    f"Доход за смену: {_fmt_money(own)}"
                )
                if dolet_out:
                    lines.append(f"  Чужие долёты: −{_fmt_money(dolet_out)}")
                if dolet_in:
                    lines.append(f"  Твои долёты: +{_fmt_money(dolet_in)}")
                lines.append(
                    f"  Твои {percent}% = {_fmt_money(salary)}"
                )
            lines.append("")

    lines.append(f"Зарплата за период: {_fmt_money(grand_total)}")

    # Кнопка CSV под отчётом
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="📊 Выгрузить в CSV",
            callback_data=f"menu:emp_csv:{start:%d.%m.%Y}:{end:%d.%m.%Y}",
        ),
    ]])
    await msg.answer("\n".join(lines), reply_markup=kb)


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


@router.message(Command("custom"))
async def custom_dates(
    msg: Message, repo: SQLiteRepository, groups_repo: GroupsRepository
) -> None:
    parts = msg.text.strip().split()
    if len(parts) != 3:
        await msg.reply("Нужно две даты через пробел.")
        return

    try:
        start = datetime.strptime(parts[1], "%d.%m.%Y")
        end = datetime.strptime(parts[2], "%d.%m.%Y").replace(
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
        now = now_msk()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        last_day = monthrange(now.year, now.month)[1]
        month_end = now.replace(day=last_day, hour=23, minute=59, second=59, microsecond=0)

        if start < month_start or end > month_end:
            await msg.reply(
                "❌ Даты должны быть в пределах текущего месяца.\n"
                f"Допустимый период: {month_start:%d.%m.%Y} — {month_end:%d.%m.%Y}"
            )
            return

    await _render_period(msg, start, end, repo, groups_repo, "кастомный период")