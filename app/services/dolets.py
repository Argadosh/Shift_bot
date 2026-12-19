"""
Сервис долётов — переводы денег между сотрудниками.

Логика:
    1. Сотрудник пишет /dolet @username + скрин.
    2. OCR читает сумму со скрина.
    3. Создаётся Dolet(status=PENDING).
    4. В группу уходит сообщение тимлиду с кнопками апрува.
    5. Тимлид жмёт ✅ или ❌.
    6. После апрува долёт учитывается в расчётах за день.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.models import Dolet, DoletStatus
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.repository import ShiftError
from app.models import Dolet, DoletStatus, Shift
from app.config import now_msk
from calendar import monthrange
from datetime import datetime, timedelta


def create_dolet(
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    *,
    group_id: int,
    account_id: int,
    from_user_id: int,       # кто работал на смене (найден по времени)
    to_user_id: int,         # кто прислал /dolet (ему прибавляется)
    from_shift_id: int | None,
    to_shift_id: int | None,
    amount: Decimal,
    dolet_date: datetime,
    screenshot_id: str | None = None,
) -> Dolet:
    dolet = Dolet(
        group_id=group_id,
        account_id=account_id,
        from_user_id=from_user_id,
        to_user_id=to_user_id,
        amount=amount,
        screenshot_id=screenshot_id,
        dolet_date=dolet_date,
        from_shift_id=from_shift_id,
        to_shift_id=to_shift_id,
        status=DoletStatus.PENDING,
        created_at=now_msk(),
    )
    repo.add_dolet(dolet)
    return dolet

def find_shift_by_time(
    repo: SQLiteRepository,
    *,
    group_id: int,
    account_id: int,
    moment: datetime,
) -> Shift | None:
    """
    Найти смену на аккаунте в группе, которая покрывает moment (МСК).
    Условие: start_at <= moment <= end_at (или до now_msk, если open).
    """
    from app.config import now_msk
    all_shifts = repo.all_shifts()
    candidates = []
    for s in all_shifts:
        if s.group_id != group_id or s.account_id != account_id:
            continue
        if s.start_at > moment:
            continue
        end = s.end_at or now_msk()
        if moment <= end:
            candidates.append(s)

    if not candidates:
        return None

    # Ближайшая по времени (минимальная разница)
    return min(candidates, key=lambda s: abs((s.start_at - moment).total_seconds()))

def approve_dolet(
    repo: SQLiteRepository,
    *,
    dolet_id: int,
    approved_by: int,
) -> Dolet:
    """
    Апрувнуть долёт. Меняет статус на APPROVED.
    """
    dolet = repo.get_dolet(dolet_id)
    if dolet is None:
        raise ShiftError("Долёт не найден.")
    if dolet.status != DoletStatus.PENDING:
        raise ShiftError(f"Долёт уже в статусе {dolet.status.value}.")

    dolet.status = DoletStatus.APPROVED
    if dolet.from_shift_id is None and dolet.dolet_date is not None:
        prev = find_previous_closed_shift(
            repo,
            group_id=dolet.group_id,
            account_id=dolet.account_id,
            user_id=dolet.from_user_id,
            before=dolet.dolet_date,
        )
        if prev is not None:
            prev.end_net = (prev.end_net or Decimal("0")) + dolet.amount
            prev.edited_by = approved_by
            prev.edited_at = now_msk()
            repo.update_shift(prev)
    dolet.approved_by = approved_by
    dolet.approved_at = now_msk()
    repo.update_dolet(dolet)
    return dolet


def reject_dolet(
    repo: SQLiteRepository,
    *,
    dolet_id: int,
    approved_by: int,
) -> Dolet:
    """Отклонить долёт."""
    dolet = repo.get_dolet(dolet_id)
    if dolet is None:
        raise ShiftError("Долёт не найден.")
    if dolet.status != DoletStatus.PENDING:
        raise ShiftError(f"Долёт уже в статусе {dolet.status.value}.")

    dolet.status = DoletStatus.REJECTED
    dolet.approved_by = approved_by
    dolet.approved_at = now_msk()
    repo.update_dolet(dolet)
    return dolet


def calc_dolet_delta_for_user(
    dolets: list[Dolet], user_id: int
) -> Decimal:
    """
    Разница между полученными и отданными долётами для пользователя.
    Учитываются только APPROVED.

    + если user_id = to_user_id (я получил)
    − если user_id = from_user_id (я отдал)
    """
    total = Decimal("0")
    for d in dolets:
        if d.status != DoletStatus.APPROVED:
            continue
        if d.to_user_id == user_id:
            total += d.amount
        if d.from_user_id == user_id:
            total -= d.amount
    return total

def _half_month_period(dt: datetime) -> tuple[datetime, datetime]:
    """Период (1–15 или 16–конец месяца) для даты dt."""
    if dt.day <= 15:
        start = dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end = dt.replace(day=15, hour=23, minute=59, second=59, microsecond=0)
    else:
        start = dt.replace(day=16, hour=0, minute=0, second=0, microsecond=0)
        last_day = monthrange(dt.year, dt.month)[1]
        end = dt.replace(day=last_day, hour=23, minute=59, second=59, microsecond=0)
    return start, end


def find_receiver_shift(
    repo: SQLiteRepository,
    *,
    group_id: int,
    account_id: int,
    user_id: int,
    moment: datetime,
) -> Shift | None:
    """
    Найти ближайшую смену получателя на том же аккаунте
    в том же или предыдущем полумесяце.
    """
    from app.models import ShiftStatus

    all_shifts = repo.all_shifts()
    candidates = [
        s for s in all_shifts
        if s.group_id == group_id
        and s.account_id == account_id
        and s.employee_id == user_id
        and s.status != ShiftStatus.OPEN   # закрытые
    ]

    if not candidates:
        return None

    # 1. Ищем в текущем полумесяце
    cur_start, cur_end = _half_month_period(moment)
    in_current = [s for s in candidates if cur_start <= s.start_at <= cur_end]
    if in_current:
        return min(in_current, key=lambda s: abs((s.start_at - moment).total_seconds()))

    # 2. Ищем в предыдущем полумесяце
    prev_end = cur_start - timedelta(seconds=1)
    prev_start, prev_end = _half_month_period(prev_end)
    in_prev = [s for s in candidates if prev_start <= s.start_at <= prev_end]
    if in_prev:
        return min(in_prev, key=lambda s: abs((s.start_at - moment).total_seconds()))

    return None

def find_previous_closed_shift(
    repo: SQLiteRepository,
    *,
    group_id: int,
    account_id: int,
    user_id: int,
    before: datetime,
) -> Shift | None:
    """Ближайшая закрытая смена сотрудника на аккаунте до момента before."""
    from app.models import ShiftStatus
    all_shifts = repo.all_shifts()
    candidates = [
        s for s in all_shifts
        if s.group_id == group_id
        and s.account_id == account_id
        and s.employee_id == user_id
        and s.status == ShiftStatus.CLOSED
        and s.end_at is not None
        and s.end_at <= before
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda s: s.end_at)