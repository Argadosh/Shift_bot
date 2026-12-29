"""
SQLite-реализация репозитория для смен, долётов и аккаунтов.

Интерфейс: те же методы, что раньше, но с учётом новой схемы:
- аккаунты вынесены в отдельную таблицу (Account)
- долёты — отдельная таблица (Dolet), не привязаны к «предыдущей смене»
- у смены есть refs_net и streams_net
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Sequence

from app.db import connect
from app.models import (
    Shift, ShiftStatus, Dolet, DoletStatus,
)


# ------------------------------------------------------------------ helpers

def _dec_to_str(d: Decimal | None) -> str | None:
    return str(d) if d is not None else None


def _str_to_dec(s: str | None) -> Decimal | None:
    return Decimal(s) if s is not None else None


def _dt_to_str(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


def _str_to_dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s is not None else None


def _row_to_shift(row) -> Shift:
    return Shift(
        id=row["id"],
        group_id=row["group_id"],
        account_id=row["account_id"],
        employee_id=row["employee_id"],

        start_net=_str_to_dec(row["start_net"]),
        start_subs_net=_str_to_dec(row["start_subs_net"]) or Decimal("0"),
        start_refs_net=_str_to_dec(row["start_refs_net"]) or Decimal("0"),
        start_streams_net=_str_to_dec(row["start_streams_net"]) or Decimal("0"),
        start_at=_str_to_dt(row["start_at"]),
        start_screenshot_id=row["start_screenshot_id"],

        end_net=_str_to_dec(row["end_net"]),
        end_subs_net=_str_to_dec(row["end_subs_net"]),
        end_refs_net=_str_to_dec(row["end_refs_net"]),
        end_streams_net=_str_to_dec(row["end_streams_net"]),
        end_at=_str_to_dt(row["end_at"]),
        end_screenshot_id=row["end_screenshot_id"],

        status=ShiftStatus(row["status"]),
        percent_used=row["percent_used"],
        is_manual=bool(row["is_manual"]),
        edited_by=row["edited_by"],
        edited_at=_str_to_dt(row["edited_at"]),
    )


def _row_to_dolet(row) -> Dolet:
    return Dolet(
        id=row["id"],
        group_id=row["group_id"],
        account_id=row["account_id"],
        from_user_id=row["from_user_id"],
        to_user_id=row["to_user_id"],
        amount=_str_to_dec(row["amount"]),
        screenshot_id=row["screenshot_id"],
        status=DoletStatus(row["status"]),
        approved_by=row["approved_by"],
        approved_at=_str_to_dt(row["approved_at"]),
        created_at=_str_to_dt(row["created_at"]),
        dolet_date=_str_to_dt(row["dolet_date"]),
        from_shift_id=row["from_shift_id"],
        to_shift_id=row["to_shift_id"],
    )


# ------------------------------------------------------------- repository

class SQLiteRepository:
    """Репозиторий для смен и долётов."""

    # ------------------------------------------------------- shifts

    def add_shift(self, shift: Shift) -> Shift:
        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO shifts
                    (group_id, account_id, employee_id,
                    start_net, start_subs_net, start_refs_net, start_streams_net,
                    start_at, start_screenshot_id,
                    end_net, end_subs_net, end_refs_net, end_streams_net,
                    end_at, end_screenshot_id,
                    status, percent_used, is_manual, edited_by, edited_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    shift.group_id, shift.account_id, shift.employee_id,
                    _dec_to_str(shift.start_net),
                    _dec_to_str(shift.start_subs_net),
                    _dec_to_str(shift.start_refs_net),
                    _dec_to_str(shift.start_streams_net),
                    _dt_to_str(shift.start_at),
                    shift.start_screenshot_id,
                    _dec_to_str(shift.end_net),
                    _dec_to_str(shift.end_subs_net),
                    _dec_to_str(shift.end_refs_net),
                    _dec_to_str(shift.end_streams_net),
                    _dt_to_str(shift.end_at),
                    shift.end_screenshot_id,
                    shift.status.value,
                    shift.percent_used,
                    1 if shift.is_manual else 0,
                    shift.edited_by,
                    _dt_to_str(shift.edited_at),
                ),
            )
            shift.id = cur.lastrowid
        return shift

    def delete_shift(self, shift_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM shifts WHERE id = ?", (shift_id,))

    def get_shift(self, shift_id: int) -> Shift | None:
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM shifts WHERE id = ?", (shift_id,)
            ).fetchone()
        return _row_to_shift(row) if row else None

    def find_open_shift(self, group_id: int, account_id: int) -> Shift | None:
        with connect() as conn:
            row = conn.execute(
                """SELECT * FROM shifts
                    WHERE group_id = ? AND account_id = ? AND status = 'open'
                    LIMIT 1""",
                (group_id, account_id),
            ).fetchone()
        return _row_to_shift(row) if row else None

    def update_shift(self, shift: Shift) -> Shift:
        if shift.id is None:
            raise ValueError("Нельзя обновить смену без id")
        with connect() as conn:
            conn.execute(
                """UPDATE shifts SET
                        start_net = ?, start_subs_net = ?, start_refs_net = ?, start_streams_net = ?,
                        end_net = ?, end_subs_net = ?, end_refs_net = ?, end_streams_net = ?,
                        end_at = ?, end_screenshot_id = ?,
                        status = ?, percent_used = ?, is_manual = ?, edited_by = ?, edited_at = ?
                    WHERE id = ?""",
                (
                    _dec_to_str(shift.start_net),
                    _dec_to_str(shift.start_subs_net),
                    _dec_to_str(shift.start_refs_net),
                    _dec_to_str(shift.start_streams_net),
                    _dec_to_str(shift.end_net),
                    _dec_to_str(shift.end_subs_net),
                    _dec_to_str(shift.end_refs_net),
                    _dec_to_str(shift.end_streams_net),
                    _dt_to_str(shift.end_at),
                    shift.end_screenshot_id,
                    shift.status.value,
                    shift.percent_used,
                    1 if shift.is_manual else 0,
                    shift.edited_by,
                    _dt_to_str(shift.edited_at),
                    shift.id,
                ),
            )
        return shift

    def all_shifts(self) -> list[Shift]:
        with connect() as conn:
            rows = conn.execute("SELECT * FROM shifts ORDER BY id").fetchall()
        return [_row_to_shift(r) for r in rows]

    def shifts_for_employee(
        self, employee_id: int, group_id: int | None = None
    ) -> list[Shift]:
        with connect() as conn:
            if group_id is None:
                rows = conn.execute(
                    "SELECT * FROM shifts WHERE employee_id = ? ORDER BY id",
                    (employee_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT * FROM shifts
                        WHERE employee_id = ? AND group_id = ?
                        ORDER BY id""",
                    (employee_id, group_id),
                ).fetchall()
        return [_row_to_shift(r) for r in rows]

    def update_percent_used_for_group(self, group_id: int, percent: int, since: datetime) -> int:
        """Обновить percent_used у всех смен группы с start_at >= since."""
        with connect() as conn:
            cur = conn.execute(
                """UPDATE shifts SET percent_used = ?
                WHERE group_id = ? AND start_at >= ?""",
                (percent, group_id, since.isoformat()),
            )
            return cur.rowcount

    # ------------------------------------------------------- dolets

    def add_dolet(self, dolet: Dolet) -> Dolet:
        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO dolets
                    (group_id, account_id, from_user_id, to_user_id,
                    amount, screenshot_id, status, approved_by,
                    approved_at, created_at,
                    dolet_date, from_shift_id, to_shift_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    dolet.group_id, dolet.account_id,
                    dolet.from_user_id, dolet.to_user_id,
                    _dec_to_str(dolet.amount),
                    dolet.screenshot_id,
                    dolet.status.value,
                    dolet.approved_by,
                    _dt_to_str(dolet.approved_at),
                    _dt_to_str(dolet.created_at),
                    _dt_to_str(dolet.dolet_date),
                    dolet.from_shift_id,
                    dolet.to_shift_id,
                ),
            )
            dolet.id = cur.lastrowid
        return dolet

    def get_dolet(self, dolet_id: int) -> Dolet | None:
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM dolets WHERE id = ?", (dolet_id,)
            ).fetchone()
        return _row_to_dolet(row) if row else None

    def update_dolet(self, dolet: Dolet) -> Dolet:
        if dolet.id is None:
            raise ValueError("Нельзя обновить долёт без id")
        with connect() as conn:
            conn.execute(
                """UPDATE dolets SET
                        status = ?, approved_by = ?, approved_at = ?
                    WHERE id = ?""",
                (
                    dolet.status.value,
                    dolet.approved_by,
                    _dt_to_str(dolet.approved_at),
                    dolet.id,
                ),
            )
        return dolet

    def dolets_for_user(
        self, user_id: int, group_id: int | None = None
    ) -> list[Dolet]:
        with connect() as conn:
            if group_id is None:
                rows = conn.execute(
                    """SELECT * FROM dolets
                        WHERE from_user_id = ? OR to_user_id = ?
                        ORDER BY id""",
                    (user_id, user_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT * FROM dolets
                        WHERE (from_user_id = ? OR to_user_id = ?)
                            AND group_id = ?
                        ORDER BY id""",
                    (user_id, user_id, group_id),
                ).fetchall()
        return [_row_to_dolet(r) for r in rows]

    def pending_dolets_for_group(self, group_id: int) -> list[Dolet]:
        with connect() as conn:
            rows = conn.execute(
                """SELECT * FROM dolets
                    WHERE group_id = ? AND status = 'pending'
                    ORDER BY id""",
                (group_id,),
            ).fetchall()
        return [_row_to_dolet(r) for r in rows]

    def dolets_for_shift(self, shift_id: int) -> list[Dolet]:
        """Все долёты, где from_shift_id == shift_id или to_shift_id == shift_id."""
        with connect() as conn:
            rows = conn.execute(
                """SELECT * FROM dolets
                    WHERE from_shift_id = ? OR to_shift_id = ?
                    ORDER BY id""",
                (shift_id, shift_id),
            ).fetchall()
        return [_row_to_dolet(r) for r in rows]