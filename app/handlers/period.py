"""
/day, /week, /month — итоги за период для сотрудника.

Показывает по каждой смене: дату, аккаунт, own, зарплату.
В конце — общий итог с учётом долётов.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message

from app.models import ShiftStatus, DoletStatus
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.services.shifts import calc_own, calc_salary
from app.services.dolets import calc_dolet_delta_for_user

router = Router(name="period")


def _money(x: Decimal) -> str:
    return f"${x:,.2f}"


def _period_bounds(kind: str) -> tuple[datetime, datetime]:
    """Границы периода: day / week / month."""
    now = datetime.utcnow()
    if kind == "day":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif kind == "week":
        start = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    elif kind == "month":
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        raise ValueError(kind)
    return start, now


async def _render_period(
    msg: Message,
    kind: str,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    user_id = msg.from_user.id
    start, end = _period_bounds(kind)

    # Смены сотрудника за период
    all_shifts = repo.shifts_for_employee(user_id)
    shifts = [
        s for s in all_shifts
        if start <= s.start_at <= end and s.status != ShiftStatus.OPEN
    ]

    if not shifts:
        await msg.answer(f"За период ({kind}) закрытых смен нет.")
        return

    # Долёты за период
    all_dolets = repo.dolets_for_user(user_id)
    dolets = [
        d for d in all_dolets
        if start <= d.created_at <= end and d.status == DoletStatus.APPROVED
    ]
    dolet_delta = calc_dolet_delta_for_user(dolets, user_id)

    # Группируем по дням, чтобы показать компактно
    by_day: dict[str, list] = {}
    for s in shifts:
        key = s.start_at.strftime("%d.%m.%Y")
        by_day.setdefault(key, []).append(s)

    lines = [f"📊 <b>Итоги за {kind}</b>"]
    lines.append(f"Период: {start:%d.%m.%Y} — {end:%d.%m.%Y}\n")

    total_own = Decimal("0")
    total_salary = Decimal("0")

    for day_key in sorted(by_day.keys(),
                          key=lambda k: datetime.strptime(k, "%d.%m.%Y")):
        lines.append(f"<b>{day_key}</b>")
        for s in by_day[day_key]:
            account = groups_repo.get_account_by_id(s.account_id)
            group = groups_repo.get_by_id(s.group_id)
            percent = group.percent if group else 20

            own = calc_own(s)
            salary = calc_salary(s, percent)
            total_own += own
            total_salary += salary

            lines.append(
                f"  • {account.name if account else '?'}: "
                f"own {_money(own)}, "
                f"{percent}% = {_money(salary)}"
            )
        lines.append("")

    lines.append(f"💰 <b>Итого own:</b> {_money(total_own)}")
    if dolet_delta != 0:
        sign = "+" if dolet_delta > 0 else ""
        lines.append(f"💸 <b>Долёты:</b> {sign}{_money(dolet_delta)}")
        lines.append(
            f"<b>Итого с долётами:</b> {_money(total_own + dolet_delta)}"
        )

    lines.append(f"<b>Зарплата (без долётов):</b> {_money(total_salary)}")
    await msg.answer("\n".join(lines))


@router.message(Command("day"))
async def cmd_day(
    msg: Message, repo: SQLiteRepository, groups_repo: GroupsRepository
) -> None:
    await _render_period(msg, "day", repo, groups_repo)


@router.message(Command("week"))
async def cmd_week(
    msg: Message, repo: SQLiteRepository, groups_repo: GroupsRepository
) -> None:
    await _render_period(msg, "week", repo, groups_repo)


@router.message(Command("month"))
async def cmd_month(
    msg: Message, repo: SQLiteRepository, groups_repo: GroupsRepository
) -> None:
    await _render_period(msg, "month", repo, groups_repo)