"""
Главное меню в ЛС. Обрабатывает callback_data, начинающиеся с "menu:".
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.keyboards.menu import (
    main_menu, groups_submenu, teamleads_submenu,
    superadmins_submenu, reports_submenu, employee_reports_submenu,
)
from app.repository_groups import GroupsRepository

router = Router(name="menu")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


def _role(groups_repo: GroupsRepository, user_id: int) -> tuple[bool, bool]:
    is_sa = groups_repo.is_superadmin(user_id)
    is_tl = bool(groups_repo.groups_for_admin(user_id))
    return is_sa, is_tl


@router.message(Command("start"))
async def cmd_start_private(msg: Message, groups_repo: GroupsRepository) -> None:
    is_sa, is_tl = _role(groups_repo, msg.from_user.id)
    await msg.answer("Выберите действие:", reply_markup=main_menu(is_sa, is_tl))


@router.callback_query(F.data == "menu:main")
async def cb_main(cb: CallbackQuery, groups_repo: GroupsRepository, state: FSMContext) -> None:
    await state.clear()
    is_sa, is_tl = _role(groups_repo, cb.from_user.id)
    await cb.message.edit_text("Выберите действие:", reply_markup=main_menu(is_sa, is_tl))
    await cb.answer()


@router.callback_query(F.data == "menu:groups")
async def cb_groups(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await cb.message.edit_text("Группы:", reply_markup=groups_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:teamleads")
async def cb_teamleads(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await cb.message.edit_text("Тимлиды:", reply_markup=teamleads_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:superadmins")
async def cb_superadmins(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await cb.message.edit_text("Супер-админы:", reply_markup=superadmins_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:reports")
async def cb_reports(cb: CallbackQuery, groups_repo: GroupsRepository) -> None:
    is_sa, is_tl = _role(groups_repo, cb.from_user.id)
    if not (is_sa or is_tl):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await cb.message.edit_text("Отчёты:", reply_markup=reports_submenu())
    await cb.answer()


@router.callback_query(F.data == "menu:employee_reports")
async def cb_employee_reports(cb: CallbackQuery) -> None:
    await cb.message.edit_text("Итоги за период:", reply_markup=employee_reports_submenu())
    await cb.answer()