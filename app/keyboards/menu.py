"""
Клавиатуры для меню в ЛС.
"""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton


def _grid(buttons: list[InlineKeyboardButton], cols: int = 2) -> list[list[InlineKeyboardButton]]:
    rows = []
    for i in range(0, len(buttons), cols):
        rows.append(buttons[i:i + cols])
    return rows

def main_reply_menu(is_sa: bool, is_tl: bool) -> ReplyKeyboardMarkup:
    if is_sa:
        buttons = [
            [KeyboardButton(text="📋 Группы")],
            [KeyboardButton(text="👔 Тимлиды")],
            [KeyboardButton(text="👑 Супер-админы")],
            [KeyboardButton(text="📊 Отчёты")],
        ]
    elif is_tl:
        buttons = [
            [KeyboardButton(text="⏳ Висящие долёты")],
            [KeyboardButton(text="✏️ Исправить смену")],
            [KeyboardButton(text="📊 Отчёты")],
        ]
    else:
        buttons = [
            [KeyboardButton(text="📊 Отчёт")],
        ]
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)

def main_menu(is_sa: bool, is_tl: bool) -> InlineKeyboardMarkup:
    if is_sa:
        buttons = [
            InlineKeyboardButton(text="📋 Группы", callback_data="menu:groups"),
            InlineKeyboardButton(text="👔 Тимлиды", callback_data="menu:teamleads"),
            InlineKeyboardButton(text="👑 Супер-админы", callback_data="menu:superadmins"),
            InlineKeyboardButton(text="📊 Отчёты", callback_data="menu:reports"),
        ]
    elif is_tl:
        buttons = [
            InlineKeyboardButton(text="⏳ Висящие долёты", callback_data="menu:pending"),
            InlineKeyboardButton(text="✏️ Исправить смену", callback_data="menu:fix"),
            InlineKeyboardButton(text="📊 Отчёты", callback_data="menu:reports"),
        ]
    else:
        buttons = [
            InlineKeyboardButton(text="📊 Итоги", callback_data="menu:employee_reports"),
            InlineKeyboardButton(text="📊 CSV", callback_data="menu:emp_csv"),
        ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))


def cancel_button() -> InlineKeyboardButton:
    return InlineKeyboardButton(text="❌ Отмена", callback_data="menu:main")


def back_button(target: str = "menu:main") -> InlineKeyboardButton:
    return InlineKeyboardButton(text="⬅ Назад", callback_data=target)


def groups_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="📋 Список групп", callback_data="menu:groups_list"),
        InlineKeyboardButton(text="✏️ Поменять имя", callback_data="menu:groups_rename"),
        InlineKeyboardButton(text="💰 Поменять процент", callback_data="menu:groups_percent"),
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:main"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))


def teamleads_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="📋 Список тимлидов", callback_data="menu:tl_list"),
        InlineKeyboardButton(text="➕ Добавить", callback_data="menu:tl_add"),
        InlineKeyboardButton(text="➖ Убрать", callback_data="menu:tl_remove"),
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:main"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))


def superadmins_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="📋 Список", callback_data="menu:sa_list"),
        InlineKeyboardButton(text="➕ Добавить", callback_data="menu:sa_add"),
        InlineKeyboardButton(text="➖ Убрать", callback_data="menu:sa_remove"),
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:main"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))


def reports_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="📊 По группе", callback_data="menu:reports_group"),
        InlineKeyboardButton(text="📊 Все группы", callback_data="menu:reports_all"),
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:main"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))


def employee_reports_submenu() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="День", callback_data="menu:emp_day"),
        InlineKeyboardButton(text="Месяц", callback_data="menu:emp_month"),
        InlineKeyboardButton(text="Текущий период", callback_data="menu:emp_period"),
        InlineKeyboardButton(text="Кастомный", callback_data="menu:emp_custom"),
        InlineKeyboardButton(text="⬅ Назад", callback_data="menu:main"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=_grid(buttons))

def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❌ Отмена", callback_data="menu:main"),
    ]])