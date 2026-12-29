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
    repo: SQLiteRepository,
    group_percent: int,
) -> str:
    if shift.end_net is None:
        raise ValueError("Смена не закрыта")

    own = calc_own(shift)
    date_str = shift.start_at.strftime("%d.%m.%Y")
    username = _username_for(groups_repo, shift.employee_id)

    all_dolets = repo.dolets_for_shift(shift.id)
    dolet_out = sum(
        (d.amount for d in all_dolets if d.status == DoletStatus.APPROVED and d.from_shift_id == shift.id),
        Decimal("0"),
    )
    dolet_in = sum(
        (d.amount for d in all_dolets if d.status == DoletStatus.APPROVED and d.to_shift_id == shift.id),
        Decimal("0"),
    )

    lines = [
        f"📅 {date_str}",
        f"👤 {username}",
        f"Аккаунт: {account_name}",
        f"НЕТТО: {_fmt_money(shift.end_net)}",
        f"Касса при закрытии смены: {_fmt_money(own)}",
    ]
    if dolet_out:
        lines.append(f"Чужие продажи: {_fmt_money(dolet_out)}")
    if dolet_in:
        lines.append(f"Долеты тебе: {_fmt_money(dolet_in)}")
        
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
    all_shifts = repo.shifts_for_employee(employee_id)
    shifts = [
        s for s in all_shifts
        if date_from <= s.start_at <= date_to and s.status != ShiftStatus.OPEN
    ]

    all_dolets = repo.dolets_for_user(employee_id)
    all_dolets = repo.dolets_for_user(employee_id)
    approved_dolets = [
        d for d in all_dolets
        if d.status == DoletStatus.APPROVED
        and d.dolet_date is not None
        and date_from <= d.dolet_date <= date_to
    ]

    minus_by_shift: dict[int, Decimal] = {}
    plus_by_shift: dict[int, Decimal] = {}
    for d in approved_dolets:
        if d.from_shift_id is not None:
            minus_by_shift[d.from_shift_id] = (
                minus_by_shift.get(d.from_shift_id, Decimal("0")) + d.amount
            )
        if d.to_shift_id is not None:
            plus_by_shift[d.to_shift_id] = (
                plus_by_shift.get(d.to_shift_id, Decimal("0")) + d.amount
            )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Group", "Date", "Account", "Open_time", "Close_time", "Own", "Dolet_minus", "Dolet_plus", "Percent" ,"Salary"])

    for s in shifts:
        group = groups_repo.get_by_id(s.group_id)
        account = groups_repo.get_account_by_id(s.account_id)
        percent = _percent_for(s, group.percent if group else 20)

        own = calc_own(s)
        plus = plus_by_shift.get(s.id, Decimal("0"))
        minus = minus_by_shift.get(s.id, Decimal("0"))
        salary = (own - minus + plus) * Decimal(percent) / Decimal(100)

        writer.writerow([
            group.name if group else "?",
            s.start_at.strftime("%d.%m.%Y"),
            account.name if account else "?",
            s.start_at.strftime("%H:%M"),
            s.end_at.strftime("%H:%M") if s.end_at else "NO CLOSE",
            f"{own:.2f}",
            f"{-minus:.2f}" if minus else "0.00",
            f"{plus:.2f}" if plus else "0.00",
            percent,
            f"{salary:.2f}",
        ])

    return output.getvalue()


# ------------------------------------------------------------------ CSV: тимлид

def csv_for_teamlead(
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    *,
    group_ids: list[int],
    date_from: datetime,
    date_to: datetime,
) -> str:
    """
    CSV для тимлида: объединяет csv_for_group по его группам.
    Заголовок — как у csv_for_group (без Teamlead, потому что
    тимлид один и тот же).
    """
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID_Shift", "Group", "Username", "Date", "Account", "Open_time", "Close_time",
        "Open_net", "Close_net", "-Dolet", "+Dolet", "Percent", "Salary",
    ])

    for gid in group_ids:
        part = csv_for_group(
            repo, groups_repo,
            group_id=gid,
            date_from=date_from, date_to=date_to,
        )
        lines = part.splitlines()
        if len(lines) <= 1:
            continue
        reader = csv.reader(lines[1:])
        for row in reader:
            writer.writerow(row)

    return output.getvalue()

def csv_for_group(
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    *,
    group_id: int,
    date_from: datetime,
    date_to: datetime,
) -> str:
    all_shifts = repo.all_shifts()
    shifts = [
        s for s in all_shifts
        if s.group_id == group_id
        and date_from <= s.start_at <= date_to
        and s.status != ShiftStatus.OPEN
    ]

    group = groups_repo.get_by_id(group_id)
    percent_default = group.percent if group else 20

    employee_ids = set(s.employee_id for s in shifts)

    all_dolets: list[Dolet] = []
    for eid in employee_ids:
        all_dolets.extend(repo.dolets_for_user(eid, group_id=group_id))
    # Уникальные по id
    seen_ids = set()
    unique_dolets: list[Dolet] = []
    for d in all_dolets:
        if d.id not in seen_ids:
            seen_ids.add(d.id)
            unique_dolets.append(d)

    # Только approved за период
    approved_dolets = [
        d for d in unique_dolets
        if d.status == DoletStatus.APPROVED
        and d.dolet_date is not None
        and date_from <= d.dolet_date <= date_to
    ]

    # Группируем по from_shift_id и to_shift_id
    minus_by_shift: dict[int, Decimal] = {}
    plus_by_shift: dict[int, Decimal] = {}
    for d in approved_dolets:
        if d.from_shift_id is not None:
            minus_by_shift[d.from_shift_id] = (
                minus_by_shift.get(d.from_shift_id, Decimal("0")) + d.amount
            )
        if d.to_shift_id is not None:
            plus_by_shift[d.to_shift_id] = (
                plus_by_shift.get(d.to_shift_id, Decimal("0")) + d.amount
            )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID_Shift", "Group", "Username", "Date", "Account", "Open_time", "Close_time",
                    "Open_net", "Close_net", "Open_sub", "Close_sub", "Dolet_minus", "Dolet_plus", "Percent", "Salary"])

    for s in shifts:
        account = groups_repo.get_account_by_id(s.account_id)
        username = _username_for(groups_repo, s.employee_id)
        percent = _percent_for(s, percent_default)

        own = calc_own(s)
        plus = plus_by_shift.get(s.id, Decimal("0"))
        minus = minus_by_shift.get(s.id, Decimal("0"))

        salary = (own - minus + plus) * Decimal(percent) / Decimal(100)

        writer.writerow([
            s.id,
            group.name if group else "?",
            username,
            s.start_at.strftime("%d.%m.%Y"),
            account.name if account else "?",
            s.start_at.strftime("%H:%M"),
            s.end_at.strftime("%H:%M") if s.end_at else "NO CLOSE",
            f"{s.start_net:.2f}",
            f"{s.end_net:.2f}" if s.end_net is not None else "0.00",
            f"{s.start_subs_net:.2f}",
            f"{s.end_subs_net:.2f}" if s.end_subs_net is not None else "0.00",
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
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID_Shift", "Group", "Teamlead", "Username", "Date", "Account", "Open_time", "Close_time",
        "Open_net", "Close_net", "Open_sub", "Close_sub", "Dolet_minus", "Dolet_plus", "Percent", "Salary",
    ])

    for group in groups_repo.list_all():
        admins = groups_repo.list_group_admins(group.id)
        if admins:
            tl_names = []
            for a in admins:
                u = groups_repo.get_user(a.user_id)
                tl_names.append(f"@{u.username}" if u and u.username else str(a.user_id))
            teamlead = ", ".join(tl_names)
        else:
            teamlead = "[EMPTY]"

        # Используем csv_for_group, чтобы не дублировать логику
        part = csv_for_group(
            repo, groups_repo,
            group_id=group.id,
            date_from=date_from, date_to=date_to,
        )

        # Пропускаем заголовок (первая строка) и добавляем teamlead
        lines = part.splitlines()
        if len(lines) <= 1:
            continue

        reader = csv.reader(lines[1:])
        for row in reader:
            # row: group, username, date, account, open_net, close_net, -dolet, +dolet, percent, salary
            if len(row) >= 11:
                # Вставляем teamlead после group
                new_row = [row[0], row[1], teamlead] + row[2:]
                writer.writerow(new_row)

    return output.getvalue()