"""
Репозиторий для групп, аккаунтов, пользователей и ролей.

Здесь всё, что не смены и не долёты:
- Group       — группа (чат)
- Account     — аккаунт внутри группы ("адидас", "найк")
- User        — все, кто писал боту (для поиска по @username)
- SuperAdmin  — несколько человек с полными правами
- GroupAdmin  — тимлиды групп (могут быть в нескольких группах)
"""
from __future__ import annotations

from datetime import datetime
from app.db import connect
from app.models import (
    Group, Account, User, SuperAdmin, GroupAdmin,
)
from app.config import now_msk


# --------------------------------------------------------------- helpers

def _row_to_group(row) -> Group:
    return Group(
        id=row["id"],
        chat_id=row["chat_id"],
        name=row["name"],
        percent=row["percent"],
        next_percent=row["next_percent"],
        next_percent_date=datetime.fromisoformat(row["next_percent_date"])
            if row["next_percent_date"] else None,
        is_verified=bool(row["is_verified"]),
        rejected=bool(row["rejected"]),
        verified_at=datetime.fromisoformat(row["verified_at"])
                    if row["verified_at"] else None,
        verified_by=row["verified_by"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _row_to_account(row) -> Account:
    return Account(
        id=row["id"],
        group_id=row["group_id"],
        name=row["name"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _row_to_user(row) -> User:
    return User(
        id=row["id"],
        user_id=row["user_id"],
        username=row["username"],
        full_name=row["full_name"],
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


def _row_to_superadmin(row) -> SuperAdmin:
    return SuperAdmin(
        id=row["id"],
        user_id=row["user_id"],
        added_by=row["added_by"],
        added_at=datetime.fromisoformat(row["added_at"]),
    )


def _row_to_group_admin(row) -> GroupAdmin:
    return GroupAdmin(
        id=row["id"],
        group_id=row["group_id"],
        user_id=row["user_id"],
        added_by=row["added_by"],
        added_at=datetime.fromisoformat(row["added_at"]),
    )


# ------------------------------------------------------------ repository

class GroupsRepository:

    # ---------------------------------------------------------- groups

    def get_by_chat_id(self, chat_id: int) -> Group | None:
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM groups WHERE chat_id = ?", (chat_id,)
            ).fetchone()
        return _row_to_group(row) if row else None

    def get_by_id(self, group_id: int) -> Group | None:
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM groups WHERE id = ?", (group_id,)
            ).fetchone()
        return _row_to_group(row) if row else None

    def get_by_name(self, name: str) -> Group | None:
        """
        Найти группу по имени (регистр не важен).
        SQLite LOWER() не работает с кириллицей, поэтому сравниваем в Python.
        """
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM groups WHERE name IS NOT NULL"
            ).fetchall()
        target = name.lower()
        for row in rows:
            if row["name"].lower() == target:
                return _row_to_group(row)
        return None

    def rename_group(self, group_id: int, new_name: str) -> None:
        """Переименовать группу. Уникальность проверит SQLite."""
        with connect() as conn:
            conn.execute(
                "UPDATE groups SET name = ? WHERE id = ?",
                (new_name, group_id),
            )

    def mark_rejected(self, group_id: int) -> None:
        """Пометить группу как отклонённую (повторная заявка запрещена)."""
        with connect() as conn:
            conn.execute(
                "UPDATE groups SET rejected = 1 WHERE id = ?",
                (group_id,),
            )

    def delete_group(self, group_id: int) -> None:
        """Удалить группу (и всё связанное — FK с ON DELETE нет, поэтому вручную)."""
        with connect() as conn:
            conn.execute("DELETE FROM dolets WHERE group_id = ?", (group_id,))
            conn.execute("DELETE FROM shifts WHERE group_id = ?", (group_id,))
            conn.execute("DELETE FROM accounts WHERE group_id = ?", (group_id,))
            conn.execute("DELETE FROM group_admins WHERE group_id = ?", (group_id,))
            conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))

    def create_pending(self, chat_id: int) -> Group:
        now = now_msk()
        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO groups (chat_id, created_at)
                    VALUES (?, ?)""",
                (chat_id, now.isoformat()),
            )
            group_id = cur.lastrowid
        return self.get_by_id(group_id)

    def approve(self, group_id: int, name: str,
                admin_tg_id: int, percent: int = 20) -> Group:
        now = now_msk()
        with connect() as conn:
            conn.execute(
                """UPDATE groups SET
                        is_verified = 1, name = ?, percent = ?,
                        verified_at = ?, verified_by = ?
                    WHERE id = ?""",
                (name, percent, now.isoformat(), admin_tg_id, group_id),
            )
        return self.get_by_id(group_id)

    def set_percent(self, group_id: int, percent: int) -> None:
        with connect() as conn:
            conn.execute(
                "UPDATE groups SET percent = ? WHERE id = ?",
                (percent, group_id),
            )

    def list_all(self) -> list[Group]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM groups ORDER BY id"
            ).fetchall()
        return [_row_to_group(r) for r in rows]

    def set_next_percent(self, group_id: int, percent: int, date: datetime) -> None:
        """Установить будущий процент (применится при открытии смены после date)."""
        with connect() as conn:
            conn.execute(
                "UPDATE groups SET next_percent = ?, next_percent_date = ? WHERE id = ?",
                (percent, date.isoformat(), group_id),
            )

    def apply_next_percent_if_due(self, group_id: int, moment: datetime) -> Group:
        """
        Если next_percent_date <= moment — применяем next_percent
        (меняем percent, сбрасываем next).
        Возвращает обновлённую группу.
        """
        group = self.get_by_id(group_id)
        if group is None:
            return None
        if (group.next_percent is not None
                and group.next_percent_date is not None
                and group.next_percent_date <= moment):
            with connect() as conn:
                conn.execute(
                    """UPDATE groups SET
                        percent = ?,
                        next_percent = NULL,
                        next_percent_date = NULL
                    WHERE id = ?""",
                    (group.next_percent, group_id),
                )
            return self.get_by_id(group_id)
        return group

    def ensure_default_accounts(self, group_id: int) -> None:
        """Создать аккаунты free и vip, если их нет."""
        for name in ("free", "vip"):
            self.get_or_create_account(group_id, name)

    def clear_next_percent(self, group_id: int) -> None:
        with connect() as conn:
            conn.execute(
                "UPDATE groups SET next_percent = NULL, next_percent_date = NULL WHERE id = ?",
                (group_id,),
            )

    # ---------------------------------------------------------- accounts

    def get_account(self, group_id: int, name: str) -> Account | None:
        """Найти аккаунт по имени (нормализованному: lower, strip)."""
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE group_id = ? AND name = ?",
                (group_id, name),
            ).fetchone()
        return _row_to_account(row) if row else None

    def get_account_by_id(self, account_id: int) -> Account | None:
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM accounts WHERE id = ?", (account_id,)
            ).fetchone()
        return _row_to_account(row) if row else None

    def get_or_create_account(self, group_id: int, name: str) -> Account:
        """
        Автоматически создаёт аккаунт, если его нет.
        Имя уже должно быть нормализовано (lower, strip).
        """
        existing = self.get_account(group_id, name)
        if existing:
            return existing
        now = now_msk()
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO accounts (group_id, name, created_at) VALUES (?, ?, ?)",
                (group_id, name, now.isoformat()),
            )
            acc_id = cur.lastrowid
        return self.get_account_by_id(acc_id)

    def list_accounts(self, group_id: int) -> list[Account]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM accounts WHERE group_id = ? ORDER BY name",
                (group_id,),
            ).fetchall()
        return [_row_to_account(r) for r in rows]

    # ---------------------------------------------------------- users

    def upsert_user(self, user_id: int, username: str | None,
                    full_name: str) -> User:
        """Обновить или создать пользователя. Вызывается middleware."""
        now = now_msk().isoformat()
        with connect() as conn:
            conn.execute(
                """INSERT INTO users (user_id, username, full_name, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        username = excluded.username,
                        full_name = excluded.full_name,
                        updated_at = excluded.updated_at""",
                (user_id, username, full_name, now),
            )
        return self.get_user(user_id)

    def get_user(self, user_id: int) -> User | None:
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
        return _row_to_user(row) if row else None

    def get_user_by_username(self, username: str) -> User | None:
        """Поиск по @username (без @). Регистр не учитывается."""
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE LOWER(username) = LOWER(?)",
                (username,),
            ).fetchone()
        return _row_to_user(row) if row else None

    # ---------------------------------------------------------- superadmins

    def is_superadmin(self, user_id: int) -> bool:
        with connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM superadmins WHERE user_id = ?", (user_id,)
            ).fetchone()
        return row is not None

    def add_superadmin(self, user_id: int, added_by: int | None) -> None:
        now = now_msk().isoformat()
        with connect() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO superadmins (user_id, added_by, added_at)
                    VALUES (?, ?, ?)""",
                (user_id, added_by, now),
            )

    def remove_superadmin(self, user_id: int) -> bool:
        with connect() as conn:
            cur = conn.execute(
                "DELETE FROM superadmins WHERE user_id = ?", (user_id,)
            )
            return cur.rowcount > 0

    def list_superadmins(self) -> list[SuperAdmin]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM superadmins ORDER BY id"
            ).fetchall()
        return [_row_to_superadmin(r) for r in rows]

    # ---------------------------------------------------------- group admins (тимлиды)

    def is_group_admin(self, group_id: int, user_id: int) -> bool:
        with connect() as conn:
            row = conn.execute(
                """SELECT 1 FROM group_admins
                    WHERE group_id = ? AND user_id = ?""",
                (group_id, user_id),
            ).fetchone()
        return row is not None

    def add_group_admin(self, group_id: int, user_id: int,
                        added_by: int) -> None:
        now = now_msk().isoformat()
        with connect() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO group_admins
                    (group_id, user_id, added_by, added_at)
                    VALUES (?, ?, ?, ?)""",
                (group_id, user_id, added_by, now),
            )

    def remove_group_admin(self, group_id: int, user_id: int) -> bool:
        with connect() as conn:
            cur = conn.execute(
                "DELETE FROM group_admins WHERE group_id = ? AND user_id = ?",
                (group_id, user_id),
            )
            return cur.rowcount > 0

    def list_group_admins(self, group_id: int) -> list[GroupAdmin]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM group_admins WHERE group_id = ? ORDER BY id",
                (group_id,),
            ).fetchall()
        return [_row_to_group_admin(r) for r in rows]

    def groups_for_admin(self, user_id: int) -> list[Group]:
        """Все группы, где пользователь — тимлид."""
        with connect() as conn:
            rows = conn.execute(
                """SELECT g.* FROM groups g
                    JOIN group_admins ga ON ga.group_id = g.id
                    WHERE ga.user_id = ?
                    ORDER BY g.id""",
                (user_id,),
            ).fetchall()
        return [_row_to_group(r) for r in rows]