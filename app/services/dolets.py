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


def create_dolet(
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    *,
    group_id: int,
    account_id: int,
    from_user_id: int,
    to_username: str,
    amount: Decimal,
    screenshot_id: str | None = None,
) -> Dolet:
    """
    Создать запрос на долёт.

    to_username — "@ivan" или "ivan". Ищем user_id в таблице users.
    Если пользователь не найден — ShiftError.
    """
    to_username = to_username.lstrip("@").strip()
    to_user = groups_repo.get_user_by_username(to_username)

    if to_user is None:
        raise ShiftError(
            f"Пользователь @{to_username} не найден. "
            f"Попросите его написать боту любое сообщение."
        )

    if to_user.user_id == from_user_id:
        raise ShiftError("Нельзя перевести долёт самому себе.")

    dolet = Dolet(
        group_id=group_id,
        account_id=account_id,
        from_user_id=from_user_id,
        to_user_id=to_user.user_id,
        amount=amount,
        screenshot_id=screenshot_id,
        status=DoletStatus.PENDING,
        created_at=datetime.utcnow(),
    )
    repo.add_dolet(dolet)
    return dolet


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
    dolet.approved_by = approved_by
    dolet.approved_at = datetime.utcnow()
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
    dolet.approved_at = datetime.utcnow()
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