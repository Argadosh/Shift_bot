"""
Сервис отчётов.

Что здесь:
    - render_shift_report: текстовый отчёт после закрытия смены
    - csv_for_employee: CSV для сотрудника (текущий месяц)
    - csv_for_group: CSV для тимлида (текущий месяц)
    - csv_for_all: CSV для супер-админа (все группы, текущий месяц)
"""
from __future__ import annotations

import csv
import io
from datetime import datetime
from decimal import Decimal

from app.models import Shift, Dolet, ShiftStatus, DoletStatus
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.services.shifts import calc_own


def _fmt_dt(dt: datetime | None) -> str:
    return dt.strftime("%d.%m.%Y") if dt else "—"


def _fmt_money(x: Decimal) -> str:
    return f"${x:,.2f}"


def _username_for(groups_repo: GroupsRepository, user_id: int) -> str:
    u = groups_repo.get_user(user_id)
    return f"@{u.username}" if u and u.username else str(user_id)


def _percent_for(shift: Shift, group_percent: int) -> int:
    """Процент, действовавший на момент открытия смены."""
    return shift.percent_used if shift.percent_used is not None else group_percent


# ------------------------------------------------------------------ текст

def render_shift_report(
    shift: Shift,
    account_name: str,
    groups_repo: GroupsRepository,
    group_percent: int,
) -> str:
    if shift.end_net is None:
        raise ValueError("Смена не закрыта")

    own = calc_own(shift)
    date_str = shift.start_at.strftime("%d.%m.%Y")
    username = _username_for(groups_repo, shift.employee_id)

    lines = [
        f"📅 {date_str}",
        f"👤 {username}",
        f"Аккаунт: {account_name}",
        f"НЕТТО: {_fmt_money(shift.end_net)}",
        f"Касса при закрытии смены: {_fmt_money(own)}",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ CSV: сотрудник

def csv_for_employee(
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    *,
    employee_id: int,
    date_from: datetime,
    date_to: datetime,
) -> str:
    """
    CSV для сотрудника: его смены за период + долёты.
    Колонки: группа, дата, аккаунт, own, -долеты, +долеты, ЗП
    """
    all_shifts = repo.shifts_for_employee(employee_id)
    shifts = [
        s for s in all_shifts
        if date_from <= s.start_at <= date_to and s.status != ShiftStatus.OPEN
    ]

    all_dolets = repo.dolets_for_user(employee_id)
    dolets = [
        d for d in all_dolets
        if date_from <= d.created_at <= date_to and d.status == DoletStatus.APPROVED
    ]

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Группа", "Дата", "Аккаунт", "Касса", "-Долеты", "+Долеты", "Процент", "ЗП"])

    # Группируем долёты по дате (день)
    dolets_by_date: dict[str, tuple[Decimal, Decimal]] = {}
    for d in dolets:
        key = d.created_at.strftime("%Y-%m-%d")
        plus, minus = dolets_by_date.get(key, (Decimal("0"), Decimal("0")))
        if d.to_user_id == employee_id:
            plus += d.amount
        if d.from_user_id == employee_id:
            minus += d.amount
        dolets_by_date[key] = (plus, minus)

    for s in shifts:
        group = groups_repo.get_by_id(s.group_id)
        account = groups_repo.get_account_by_id(s.account_id)
        percent = _percent_for(s, group.percent if group else 20)

        own = calc_own(s)
        day_key = s.start_at.strftime("%Y-%m-%d")
        plus, minus = dolets_by_date.get(day_key, (Decimal("0"), Decimal("0")))

        salary = (own - minus + plus) * Decimal(percent) / Decimal(100)

        writer.writerow([
            group.name if group else "?",
            s.start_at.strftime("%d.%m.%Y"),
            account.name if account else "?",
            f"{own:.2f}",
            f"{-minus:.2f}" if minus else "0.00",
            f"{plus:.2f}" if plus else "0.00",
            percent,
            f"{salary:.2f}",
        ])

    return output.getvalue()


# ------------------------------------------------------------------ CSV: тимлид

def csv_for_group(
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    *,
    group_id: int,
    date_from: datetime,
    date_to: datetime,
) -> str:
    """
    CSV для тимлида: все смены группы за период.
    Колонки: группа, username, дата, аккаунт, own, -долеты, +долеты, ЗП
    """
    all_shifts = repo.all_shifts()
    shifts = [
        s for s in all_shifts
        if s.group_id == group_id
        and date_from <= s.start_at <= date_to
        and s.status != ShiftStatus.OPEN
    ]

    group = groups_repo.get_by_id(group_id)
    percent_default = group.percent if group else 20

    # Собираем долёты по группе
    employee_ids = set(s.employee_id for s in shifts)
    dolets_by_emp: dict[int, list[Dolet]] = {}
    for eid in employee_ids:
        dolets_by_emp[eid] = [
            d for d in repo.dolets_for_user(eid, group_id=group_id)
            if d.status == DoletStatus.APPROVED
            and date_from <= d.created_at <= date_to
        ]

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Группа", "Сотрудник", "Дата", "Аккаунт", "Касса", "-Долеты", "+Долеты", "Процент", "ЗП"])

    for s in shifts:
        account = groups_repo.get_account_by_id(s.account_id)
        username = _username_for(groups_repo, s.employee_id)
        percent = _percent_for(s, percent_default)

        own = calc_own(s)
        day_key = s.start_at.strftime("%Y-%m-%d")

        plus, minus = Decimal("0"), Decimal("0")
        for d in dolets_by_emp.get(s.employee_id, []):
            if d.created_at.strftime("%Y-%m-%d") != day_key:
                continue
            if d.to_user_id == s.employee_id:
                plus += d.amount
            if d.from_user_id == s.employee_id:
                minus += d.amount

        salary = (own - minus + plus) * Decimal(percent) / Decimal(100)

        writer.writerow([
            group.name if group else "?",
            username,
            s.start_at.strftime("%d.%m.%Y"),
            account.name if account else "?",
            f"{own:.2f}",
            f"{-minus:.2f}" if minus else "0.00",
            f"{plus:.2f}" if plus else "0.00",
            percent,
            f"{salary:.2f}",
        ])

    return output.getvalue()


# ------------------------------------------------------------------ CSV: супер-админ

def csv_for_all(
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    *,
    date_from: datetime,
    date_to: datetime,
) -> str:
    """
    CSV для супер-админа: все группы в одной таблице.
    Колонки: Группа, Тимлид, Дата, Аккаунт, Касса, -Долеты, +Долеты, Процент, ЗП
    Группировка по группам.
    """
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Группа", "Тимлид", "Дата", "Аккаунт", "Касса", "-Долеты", "+Долеты", "Процент", "ЗП"])

    for group in groups_repo.list_all():
        # Тимлид(ы) группы — берём первого (или всех через запятую)
        admins = groups_repo.list_group_admins(group.id)
        if admins:
            tl_names = []
            for a in admins:
                u = groups_repo.get_user(a.user_id)
                tl_names.append(f"@{u.username}" if u and u.username else str(a.user_id))
            teamlead = ", ".join(tl_names)
        else:
            teamlead = "—"

        # Смены группы за период
        all_shifts = repo.all_shifts()
        shifts = [
            s for s in all_shifts
            if s.group_id == group.id
            and date_from <= s.start_at <= date_to
            and s.status != ShiftStatus.OPEN
        ]

        if not shifts:
            continue

        # Долёты по сотрудникам группы
        employee_ids = set(s.employee_id for s in shifts)
        dolets_by_emp: dict[int, list[Dolet]] = {}
        for eid in employee_ids:
            dolets_by_emp[eid] = [
                d for d in repo.dolets_for_user(eid, group_id=group.id)
                if d.status == DoletStatus.APPROVED
                and date_from <= d.created_at <= date_to
            ]

        # Сортируем смены по дате (внутри группы)
        shifts.sort(key=lambda s: s.start_at)

        for s in shifts:
            account = groups_repo.get_account_by_id(s.account_id)
            percent = _percent_for(s, group.percent)

            own = calc_own(s)
            day_key = s.start_at.strftime("%Y-%m-%d")

            plus, minus = Decimal("0"), Decimal("0")
            for d in dolets_by_emp.get(s.employee_id, []):
                if d.created_at.strftime("%Y-%m-%d") != day_key:
                    continue
                if d.to_user_id == s.employee_id:
                    plus += d.amount
                if d.from_user_id == s.employee_id:
                    minus += d.amount

            salary = (own - minus + plus) * Decimal(percent) / Decimal(100)

            writer.writerow([
                group.name or group.chat_id,
                teamlead,
                s.start_at.strftime("%d.%m.%Y"),
                account.name if account else "?",
                f"{own:.2f}",
                f"{-minus:.2f}" if minus else "0.00",
                f"{plus:.2f}" if plus else "0.00",
                percent,
                f"{salary:.2f}",
            ])

    return output.getvalue()