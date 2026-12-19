"""
Здесь описано, КАКИЕ поля у сущностей, но НЕ описано, как их хранить
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum

from app.config import now_msk


class ShiftStatus(str, Enum):
    OPEN = "open"
    CLOSED = "closed"
    AUTO_CLOSED = "auto_closed"

class DoletStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"

@dataclass
class Group:
    """
    Группа (чат) в Telegram, в которой работает бот.
    """
    chat_id: int
    created_at: datetime

    id: int | None = None
    name: str | None = None          # "Команда 1", задаёт супер-админ
    percent: int = 20                # % сотруднику
    next_percent: int | None = None
    next_percent_date: datetime | None = None
    is_verified: bool = False
    rejected: bool = False 
    verified_at: datetime | None = None
    verified_by: int | None = None

@dataclass
class SuperAdmin:
    """
    Супер-админ. Может быть несколько. Назначаются другими супер-админами.
    Первый задаётся в .env (SUPERADMIN_ID).
    """
    user_id: int
    added_by: int | None = None      # None — первый из .env
    added_at: datetime = field(default_factory=now_msk)
    id: int | None = None

@dataclass
class GroupAdmin:
    """Тимлид группы. Может быть в нескольких группах."""
    group_id: int
    user_id: int
    added_by: int
    added_at: datetime
    id: int | None = None

@dataclass
class User:
    """
    Пользователь бота (сотрудник, тимлид, супер-админ).
    Нужен для поиска по @username (например, в /dolet @ivan).
    Обновляется middleware при каждом сообщении.
    """
    user_id: int
    username: str | None
    full_name: str
    updated_at: datetime
    id: int | None = None

@dataclass
class Account:
    group_id: int
    name: str
    created_at: datetime
    id: int | None = None

@dataclass
class Shift:
    """
    Одна смена сотрудника на одном аккаунте.
    """
    group_id: int
    account_id: int
    employee_id: int              # tg_id

    start_net: Decimal            # общий чистый доход на входе
    start_subs_net: Decimal       # чистый доход по подпискам на входе
    start_refs_net: Decimal       # чистый доход по рефералам на входе
    start_streams_net: Decimal    # чистый доход по стримам на входе
    start_at: datetime

    id: int | None = None
    end_net: Decimal | None = None
    end_subs_net: Decimal | None = None
    end_refs_net: Decimal | None = None
    end_streams_net: Decimal | None = None
    end_at: datetime | None = None

    status: ShiftStatus = ShiftStatus.OPEN
    percent_used: int | None = None

    start_screenshot_id: str | None = None
    end_screenshot_id: str | None = None

    is_manual: bool = False       # создана вручную тимлидом
    edited_by: int | None = None  # кто последний редактировал
    edited_at: datetime | None = None

@dataclass
class Dolet:
    """
    Перевод денег от одного сотрудника другому.

    Создаётся, когда сотрудник пишет /dolet @username + скриншот.
    Сумма берётся со скриншота (OCR).
    """
    group_id: int
    account_id: int               # на каком аккаунте
    from_user_id: int             # кто отправил (у кого вычитается)
    to_user_id: int               # кому начисляется (кого тегнули)
    amount: Decimal
    screenshot_id: str | None
    target_shift_id: int | None = None

    id: int | None = None
    status: DoletStatus = DoletStatus.PENDING
    approved_by: int | None = None
    approved_at: datetime | None = None
    dolet_date: datetime | None = None      # дата+время долёта (МСК)
    from_shift_id: int | None = None
    to_shift_id: int | None = None
    created_at: datetime = field(default_factory=now_msk)
