"""
Сервис отчётов.

Собирает данные для:
    - текстового отчёта в группу (после закрытия смены)
    - CSV-выгрузки для сотрудника
    - CSV-выгрузки для тимлида / супер-админа
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta
from decimal import Decimal

from app.models import Shift, Dolet, ShiftStatus, DoletStatus, Group, Account
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.services.shifts import calc_own, calc_salary
from app.services.dolets import calc_dolet_delta_for_user


def _money(x: Decimal) -> str:
    return f"${x:,.2f}"


def _fmt_dt(dt: datetime | None) -> str:
    return dt.strftime("%d.%m.%Y %H:%M") if dt else "—"


# ------------------------------------------------------------------ текстовый отчёт

def render_shift_report(
    shift: Shift,
    account: Account,
    percent: int,
) -> str:
    """
    Текстовый отчёт после закрытия смены. Отправляется в группу.
    """
    if shift.end_net is None:
        raise ValueError("Смена не закрыта")

    own = calc_own(shift)
    salary = calc_salary(shift, percent)
    total = shift.end_net - shift.start_net
    subs = (shift.end_subs_net or Decimal("0")) - shift.start_subs_net
    refs = (shift.end_refs_net or Decimal("0")) - shift.start_refs_net
    streams = (shift.end_streams_net or Decimal("0")) - shift.start_streams_net

    date_str = shift.start_at.strftime("%d.%m.%Y")
    lines = [
        f"📅 {date_str}",
        f"👤 Сотрудник: {shift.employee_id}",
        "",
        f"Аккаунт: {account.name}",
        f"Касса с долётами: {_money(total)}",
        f"Подписки (дельта): {_money(subs)}",
        f"Рефералы (дельта): {_money(refs)}",
        f"Стримы (дельта): {_money(streams)}",
        f"Твой доход за смену: {_money(own)}",
        f"Твой процент ({percent}%): {_money(salary)}",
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
    CSV для сотрудника: все смены за период + долёты за период.

    Колонки: Date, Account, Time, sum_start, sum_end, +Dolet, -Dolet, Salary
    """
    # 1. Смены за период
    all_shifts = repo.shifts_for_employee(employee_id)
    shifts = [
        s for s in all_shifts
        if date_from <= s.start_at <= date_to and s.status != ShiftStatus.OPEN
    ]

    # 2. Долёты за период
    all_dolets = repo.dolets_for_user(employee_id)
    dolets = [
        d for d in all_dolets
        if date_from <= d.created_at <= date_to and d.status == DoletStatus.APPROVED
    ]

    # 3. Собираем CSV
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Date", "Account", "Time (UTC)",
        "sum_start", "sum_end", "+Dolet", "-Dolet", "Salary"
    ])

    # Группируем долёты по дате, чтобы привязать к сменам
    # (упрощённо: все долёты за день — в первую смену дня)
    dolets_by_date: dict[str, tuple[Decimal, Decimal]] = {}
    for d in dolets:
        day_key = d.created_at.strftime("%Y-%m-%d")
        plus, minus = dolets_by_date.get(day_key, (Decimal("0"), Decimal("0")))
        if d.to_user_id == employee_id:
            plus += d.amount
        if d.from_user_id == employee_id:
            minus += d.amount
        dolets_by_date[day_key] = (plus, minus)

    for s in shifts:
        group = groups_repo.get_by_id(s.group_id)
        account = groups_repo.get_account_by_id(s.account_id)
        percent = group.percent if group else 20

        own = calc_own(s)
        salary = calc_salary(s, percent)
        day_key = s.start_at.strftime("%Y-%m-%d")

        plus_dolet, minus_dolet = dolets_by_date.get(day_key, (Decimal("0"), Decimal("0")))
        # Долёты учитываем в salary
        final_salary = (own + plus_dolet - minus_dolet) * Decimal(percent) / Decimal(100)

        writer.writerow([
            s.start_at.strftime("%d.%m.%Y"),
            account.name if account else "?",
            s.start_at.strftime("%H:%M"),
            f"{s.start_net:.2f}",
            f"{s.end_net:.2f}" if s.end_net is not None else "0.00",
            f"{plus_dolet:.2f}",
            f"{minus_dolet:.2f}",
            f"{final_salary:.2f}",
        ])

    return output.getvalue()


# ------------------------------------------------------------------ CSV: тимлид / супер-админ

def csv_for_group(
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    *,
    group_id: int,
    date_from: datetime,
    date_to: datetime,
) -> str:
    """
    CSV по всем сотрудникам одной группы.
    Колонки: Date, Employee, Account, Time, sum_start, sum_end, own, +Dolet, -Dolet, Salary
    """
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Date", "Employee", "Account", "Time (UTC)",
        "sum_start", "sum_end", "own", "+Dolet", "-Dolet", "Salary"
    ])

    group = groups_repo.get_by_id(group_id)
    percent = group.percent if group else 20

    # Все смены группы за период
    all_shifts = repo.all_shifts()
    shifts = [
        s for s in all_shifts
        if s.group_id == group_id
        and date_from <= s.start_at <= date_to
        and s.status != ShiftStatus.OPEN
    ]

    # Долёты группы за период
    with_g = [d for d in repo.pending_dolets_for_group(group_id)]  # pending
    # approved не удобно, добавим метод позже, пока считаем через dolets_for_user
    # (упростим: пробежим по всем dolets_for_user, которых знаем)

    # Собираем уникальных сотрудников из смен
    employee_ids = set(s.employee_id for s in shifts)
    dolets_by_employee: dict[int, list[Dolet]] = {eid: [] for eid in employee_ids}
    for eid in employee_ids:
        dolets_by_employee[eid] = [
            d for d in repo.dolets_for_user(eid, group_id=group_id)
            if d.status == DoletStatus.APPROVED
            and date_from <= d.created_at <= date_to
        ]

    for s in shifts:
        account = groups_repo.get_account_by_id(s.account_id)
        employee = groups_repo.get_user(s.employee_id)
        emp_label = (f"@{employee.username}" if employee and employee.username
                    else str(s.employee_id))

        own = calc_own(s)
        salary = calc_salary(s, percent)

        # Считаем долёты за тот же день, что и смена
        day_key = s.start_at.strftime("%Y-%m-%d")
        plus, minus = Decimal("0"), Decimal("0")
        for d in dolets_by_employee.get(s.employee_id, []):
            if d.created_at.strftime("%Y-%m-%d") != day_key:
                continue
            if d.to_user_id == s.employee_id:
                plus += d.amount
            if d.from_user_id == s.employee_id:
                minus += d.amount

        final_salary = (own + plus - minus) * Decimal(percent) / Decimal(100)

        writer.writerow([
            s.start_at.strftime("%d.%m.%Y"),
            emp_label,
            account.name if account else "?",
            s.start_at.strftime("%H:%M"),
            f"{s.start_net:.2f}",
            f"{s.end_net:.2f}" if s.end_net is not None else "0.00",
            f"{own:.2f}",
            f"{plus:.2f}",
            f"{minus:.2f}",
            f"{final_salary:.2f}",
        ])

    return output.getvalue()