"""
Сервис смен — бизнес-правила.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.models import Shift, ShiftStatus
from app.repository import ShiftError
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.config import now_msk

def open_shift(
    repo: SQLiteRepository,
    *,
    group_id: int,
    account_id: int,
    employee_id: int,
    start_net: Decimal,
    start_subs_net: Decimal,
    start_refs_net: Decimal,
    start_streams_net: Decimal,
    percent: int,
    screenshot_id: str | None = None,
    now: datetime | None = None,
) -> tuple[Shift, Shift | None]:
    now = now or now_msk()

    # 1. Ищем открытую смену на этом аккаунте
    old = repo.find_open_shift(group_id, account_id)

    # 2. Если есть — автозакрываем
    if old is not None:
        old.end_net = start_net
        old.end_subs_net = start_subs_net
        old.end_refs_net = start_refs_net
        old.end_streams_net = start_streams_net
        old.end_at = now
        old.status = ShiftStatus.AUTO_CLOSED
        repo.update_shift(old)

    # 3. Создаём новую
    shift = Shift(
        group_id=group_id,
        account_id=account_id,
        employee_id=employee_id,
        start_net=start_net,
        start_subs_net=start_subs_net,
        start_refs_net=start_refs_net,
        start_streams_net=start_streams_net,
        start_at=now,
        start_screenshot_id=screenshot_id,
        percent_used=percent, 
    )
    repo.add_shift(shift)
    return shift, old


def close_shift(
    repo: SQLiteRepository,
    *,
    group_id: int,
    account_id: int,
    employee_id: int,
    end_net: Decimal,
    end_subs_net: Decimal,
    end_refs_net: Decimal,
    end_streams_net: Decimal,
    screenshot_id: str | None = None,
    now: datetime | None = None,
) -> Shift:
    open_shift_obj = repo.find_open_shift(group_id, account_id)
    if open_shift_obj is None:
        raise ShiftError("Нет открытой смены на этом аккаунте.")
    if open_shift_obj.employee_id != employee_id:
        raise ShiftError(
            "Смена открыта другим сотрудником. Закрыть её можете только вы — "
            "если это ваша смена."
        )

    open_shift_obj.end_net = end_net
    open_shift_obj.end_subs_net = end_subs_net
    open_shift_obj.end_refs_net = end_refs_net
    open_shift_obj.end_streams_net = end_streams_net
    open_shift_obj.end_at = now or now_msk()
    open_shift_obj.end_screenshot_id = screenshot_id
    open_shift_obj.status = ShiftStatus.CLOSED
    repo.update_shift(open_shift_obj)
    return open_shift_obj


def calc_own(shift: Shift) -> Decimal:
    """
    Свои продажи за смену.

    own = (end_net - start_net)
        - (end_subs - start_subs)
        - (end_refs - start_refs)
        - (end_streams - start_streams)
    """
    if (shift.end_net is None or shift.end_subs_net is None
            or shift.end_refs_net is None or shift.end_streams_net is None):
        raise ValueError("Смена не закрыта")

    total = shift.end_net - shift.start_net
    subs = shift.end_subs_net - shift.start_subs_net
    refs = shift.end_refs_net - shift.start_refs_net
    streams = shift.end_streams_net - shift.start_streams_net
    return total - subs - refs - streams


def calc_salary(shift: Shift, percent: int) -> Decimal:
    """Зарплата за смену = own × percent / 100."""
    own = calc_own(shift)
    return (own * Decimal(percent) / Decimal(100)).quantize(Decimal("0.01"))