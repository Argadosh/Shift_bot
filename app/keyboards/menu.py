"""
Клавиатуры для меню в ЛС.
"""
from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton, InlineKeyboardMarkup,
    KeyboardButton, ReplyKeyboardMarkup,
)


def _grid(buttons: list[InlineKeyboardButton], cols: int = 2) -> list[list[InlineKeyboardButton]]:
    rows = []
    for i in range(0, len(buttons), cols):
        rows.append(buttons[i:i + cols])
    return rows

# ---------------------------------------------------------------- Пагинация списков

def paginate(items: list, page: int, per_page: int = 5) -> tuple[list, int, bool, bool]:
    total = len(items)
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    start = page * per_page
    end = start + per_page
    return items[start:end], total_pages, page > 0, page < total_pages - 1


def pagination_row(prefix: str, page: int, total_pages: int, has_prev: bool, has_next: bool) -> list[InlineKeyboardButton]:
    row = []
    if has_prev:
        row.append(InlineKeyboardButton(text="⬅", callback_data=f"{prefix}:page:{page - 1}"))
    row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop"))
    if has_next:
        row.append(InlineKeyboardButton(text="➡", callback_data=f"{prefix}:page:{page + 1}"))
    return row

# ---------------------------------------------------------------- Reply-меню

def main_reply_menu(is_sa: bool, is_tl: bool) -> ReplyKeyboardMarkup:
    if is_sa:
        buttons = [
            [KeyboardButton(text="📋 Группы"), KeyboardButton(text="👔 Тимлиды")],
            [KeyboardButton(text="👑 Супер-админы"), KeyboardButton(text="📊 Отчёты")],
        ]
    elif is_tl:
        buttons = [
            [KeyboardButton(text="⏳ Висящие долёты"), KeyboardButton(text="✏️ Исправить смену")],
            [KeyboardButton(text="📊 Отчёты")],
        ]
    else:
        buttons = [
            [KeyboardButton(text="За день"), KeyboardButton(text="За период")],
            [KeyboardButton(text="За месяц"), KeyboardButton(text="Кастомная дата")],
        ]
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)

# ---------------------------------------------------------------- Долеты для тимлида

def pending_item_kb(dolet_id: int) -> InlineKeyboardMarkup:
    """Клавиатура для одного pending-долёта (апрув/реджект/назад)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Апрувить", callback_data=f"approve_dolet:{dolet_id}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject_dolet:{dolet_id}"),
        ],
        [InlineKeyboardButton(text="⬅ Назад", callback_data="menu:pending")],
    ])


def pending_list_kb(dolet_ids: list[int], items: list[str]) -> InlineKeyboardMarkup:
    """
    Клавиатура списка pending-долётов.
    dolet_ids — id долётов, items — подписи кнопок.
    """
    buttons = [
        [InlineKeyboardButton(text=label, callback_data=f"menu:pending_item:{did}")]
        for did, label in zip(dolet_ids, items)
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

# ---------------------------------------------------------------- исправить смену для тимлида

def shift_list_kb(items: list[tuple[int, str]], page: int = 0) -> InlineKeyboardMarkup:
    slice_, total_pages, has_prev, has_next = paginate(items, page)
    buttons = [
        [InlineKeyboardButton(text=label, callback_data=f"menu:fix_shift:{sid}")]
        for sid, label in slice_
    ]
    if total_pages > 1:
        buttons.append(pagination_row("menu:fix", page, total_pages, has_prev, has_next))
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def fix_shift_kb(shift_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:fix"),
    ]])

# ---------------------------------------------------------------- отчеты для тимлида

def teamlead_reports_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="📊 По моим сменам", callback_data="menu:tl_reports_shifts"),
        InlineKeyboardButton(text="📊 По моим группам", callback_data="menu:tl_reports_groups"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))


def teamlead_shifts_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="За день", callback_data="menu:tl_shift_day"),
        InlineKeyboardButton(text="За период", callback_data="menu:tl_shift_period"),
        InlineKeyboardButton(text="За месяц", callback_data="menu:tl_shift_month"),
        InlineKeyboardButton(text="Кастомная дата", callback_data="menu:tl_shift_custom"),
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:tl_reports"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))


def teamlead_groups_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="📊 По группе", callback_data="menu:tl_reports_group"),
        InlineKeyboardButton(text="📊 По всем группам", callback_data="menu:tl_reports_all"),
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:tl_reports"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))


def group_list_kb(
    items: list[tuple[int, str]],
    page: int = 0,
    prefix: str = "menu:tl_reports_group",
    back: str | None = "menu:tl_reports",
) -> InlineKeyboardMarkup:
    slice_, total_pages, has_prev, has_next = paginate(items, page)
    buttons = [
        [InlineKeyboardButton(text=label, callback_data=f"{prefix}:{gid}")]
        for gid, label in slice_
    ]
    if total_pages > 1:
        buttons.append(pagination_row(prefix, page, total_pages, has_prev, has_next))
    if back:
        buttons.append([InlineKeyboardButton(text="⬅ Назад", callback_data=back)])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

# ---------------------------------------------------------------- Список групп для супер-админов

def superadmin_group_item_kb(group_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✏️ Поменять имя", callback_data=f"menu:sa_group_rename:{group_id}"),
            InlineKeyboardButton(text="💰 Поменять процент", callback_data=f"menu:sa_group_percent:{group_id}"),
        ],
        [
            InlineKeyboardButton(text="➕ Добавить тимлида", callback_data=f"menu:sa_group_tl_add:{group_id}"),
            InlineKeyboardButton(text="➖ Убрать тимлида", callback_data=f"menu:sa_group_tl_remove:{group_id}"),
        ],
        [InlineKeyboardButton(text="⬅ Назад", callback_data="menu:sa_groups")],
    ])

# ---------------------------------------------------------------- Список тимлидов для супер-админов

def superadmin_tl_item_kb(group_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="➕ Добавить тимлида", callback_data=f"menu:sa_group_tl_add:{group_id}"),
            InlineKeyboardButton(text="➖ Убрать тимлида", callback_data=f"menu:sa_group_tl_remove:{group_id}"),
        ],
        [InlineKeyboardButton(text="⬅ Назад", callback_data="menu:sa_teamleads")],
    ])

# ---------------------------------------------------------------- Список супер-админов

def superadmin_sa_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="➕ Добавить", callback_data="menu:sa_sa_add"),
        InlineKeyboardButton(text="➖ Убрать", callback_data="menu:sa_sa_remove"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))

# ---------------------------------------------------------------- Отчеты для супер-админов

def superadmin_reports_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="📊 По группе", callback_data="menu:sa_reports_group"),
        InlineKeyboardButton(text="📊 По всем группам", callback_data="menu:sa_reports_all"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))


# ---------------------------------------------------------------- списки для супер-админов

def sa_groups_list_kb(items: list[tuple[int, str]], page: int = 0) -> InlineKeyboardMarkup:
    slice_, total_pages, has_prev, has_next = paginate(items, page)
    buttons = [
        [InlineKeyboardButton(text=label, callback_data=f"menu:sa_group:{gid}")]
        for gid, label in slice_
    ]
    if total_pages > 1:
        buttons.append(pagination_row("menu:sa_groups", page, total_pages, has_prev, has_next))
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def sa_teamleads_list_kb(items: list[tuple[int, str]], page: int = 0) -> InlineKeyboardMarkup:
    slice_, total_pages, has_prev, has_next = paginate(items, page)
    buttons = [
        [InlineKeyboardButton(text=label, callback_data=f"menu:sa_tl_group:{gid}")]
        for gid, label in slice_
    ]
    if total_pages > 1:
        buttons.append(pagination_row("menu:sa_teamleads", page, total_pages, has_prev, has_next))
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def sa_reports_group_kb(items: list[tuple[int, str]], page: int = 0) -> InlineKeyboardMarkup:
    slice_, total_pages, has_prev, has_next = paginate(items, page)
    buttons = [
        [InlineKeyboardButton(text=label, callback_data=f"menu:sa_reports_group:{gid}")]
        for gid, label in slice_
    ]
    if total_pages > 1:
        buttons.append(pagination_row("menu:sa_reports_group", page, total_pages, has_prev, has_next))
    return InlineKeyboardMarkup(inline_keyboard=buttons)

# ---------------------------------------------------------------- Inline (общие)

def open_shift_kb(shift_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="❌ Отменить открытие",
            callback_data=f"cancel_open:{shift_id}",
        ),
    ]])


def close_shift_kb(shift_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text="❌ Отменить закрытие",
            callback_data=f"cancel_close:{shift_id}",
        ),
    ]])

def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❌ Отмена", callback_data="menu:main"),
    ]])


def back_button(target: str = "menu:main") -> InlineKeyboardButton:
    return InlineKeyboardButton(text="⬅ Назад", callback_data=target)


def account_choice_kb(kind: str) -> InlineKeyboardMarkup:
    """kind: 'open' или 'close'. Кнопки free / vip в одной строке."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="free", callback_data=f"shift_acc:{kind}:free"),
        InlineKeyboardButton(text="vip", callback_data=f"shift_acc:{kind}:vip"),
    ]])