"""
Подключение к SQLite и создание схемы.

ВНИМАНИЕ: init_db() удаляет старые таблицы и создаёт заново.
Для разработки — норм. Для продакшена — нужны миграции (Alembic).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "shift_bot.db"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _drop_old_tables() -> None:
    with connect() as conn:
        conn.executescript("""
        DROP TABLE IF EXISTS dolets;
        DROP TABLE IF EXISTS shifts;
        DROP TABLE IF EXISTS accounts;
        DROP TABLE IF EXISTS users;
        DROP TABLE IF EXISTS group_admins;
        DROP TABLE IF EXISTS superadmins;
        DROP TABLE IF EXISTS groups;
        """)
        try:
            conn.execute("DELETE FROM sqlite_sequence")
        except sqlite3.OperationalError:
            pass


def init_db() -> None:
    _drop_old_tables()

    with connect() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS groups (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id       INTEGER NOT NULL UNIQUE,
            name          TEXT    UNIQUE,            -- уникальное имя группы
            percent       INTEGER NOT NULL DEFAULT 20,
            is_verified   INTEGER NOT NULL DEFAULT 0,
            verified_at   TEXT,
            verified_by   INTEGER,
            created_at    TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS superadmins (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL UNIQUE,
            added_by    INTEGER,
            added_at    TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS group_admins (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id    INTEGER NOT NULL REFERENCES groups(id),
            user_id     INTEGER NOT NULL,
            added_by    INTEGER NOT NULL,
            added_at    TEXT    NOT NULL,
            UNIQUE (group_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS users (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL UNIQUE,
            username    TEXT,
            full_name   TEXT NOT NULL,
            updated_at  TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_users_username
            ON users (username);

        CREATE TABLE IF NOT EXISTS accounts (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id    INTEGER NOT NULL REFERENCES groups(id),
            name        TEXT    NOT NULL,
            created_at  TEXT    NOT NULL,
            UNIQUE (group_id, name)
        );

        CREATE TABLE IF NOT EXISTS shifts (
            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id           INTEGER NOT NULL REFERENCES groups(id),
            account_id         INTEGER NOT NULL REFERENCES accounts(id),
            employee_id        INTEGER NOT NULL,

            start_net          TEXT NOT NULL,
            start_subs_net     TEXT NOT NULL DEFAULT '0',
            start_refs_net     TEXT NOT NULL DEFAULT '0',
            start_streams_net  TEXT NOT NULL DEFAULT '0',
            start_at           TEXT NOT NULL,
            start_screenshot_id TEXT,

            end_net            TEXT,
            end_subs_net       TEXT,
            end_refs_net       TEXT,
            end_streams_net    TEXT,
            end_at             TEXT,
            end_screenshot_id  TEXT,

            status             TEXT NOT NULL DEFAULT 'open',
            percent_used       INTEGER,              -- процент на момент открытия
            is_manual          INTEGER NOT NULL DEFAULT 0,
            edited_by          INTEGER,
            edited_at          TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_shifts_open
            ON shifts (group_id, account_id, status);

        CREATE INDEX IF NOT EXISTS idx_shifts_employee
            ON shifts (employee_id, start_at);

        CREATE TABLE IF NOT EXISTS dolets (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id      INTEGER NOT NULL REFERENCES groups(id),
            account_id    INTEGER NOT NULL REFERENCES accounts(id),
            from_user_id  INTEGER NOT NULL,
            to_user_id    INTEGER NOT NULL,
            amount        TEXT    NOT NULL,
            screenshot_id TEXT,
            status        TEXT    NOT NULL DEFAULT 'pending',
            approved_by   INTEGER,
            approved_at   TEXT,
            created_at    TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_dolets_to
            ON dolets (to_user_id, status);
        CREATE INDEX IF NOT EXISTS idx_dolets_from
            ON dolets (from_user_id, status);
        """)