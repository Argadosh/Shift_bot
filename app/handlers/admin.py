"""
Хендлеры для управления (тимлиды и супер-админы).

Что здесь:
    - /pending — список висящих долётов (ожидают апрува)
    - /fix — ручное редактирование закрытой смены
    - /add_shift — создать смену вручную
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)

from app.models import Shift, ShiftStatus, Group
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.services.shifts import calc_own, calc_salary
from app.config import now_msk

from aiogram.enums import ChatType
router = Router(name="admin")
router.message.filter(F.chat.type == ChatType.PRIVATE)


@router.message(F.text == "/cancel")
async def cmd_cancel(msg: Message, state: FSMContext) -> None:
    current = await state.get_state()
    if current is None:
        await msg.answer("Вы не в каком-либо режиме.")
        return
    await state.clear()
    await msg.answer("✅ Режим отменён.")

# ---------------------------------------------------------------- /pending

@router.message(F.text == "/pending")
async def cmd_pending(
    msg: Message,
    groups_repo: GroupsRepository,
    repo: SQLiteRepository,
) -> None:
    user_id = msg.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    # Определяем, какие группы проверять
    if is_sa:
        groups = groups_repo.list_all()
    elif my_groups:
        groups = my_groups
    else:
        await msg.answer("Нет прав.")
        return

    found = []
    for g in groups:
        pending = repo.pending_dolets_for_group(g.id)
        for d in pending:
            found.append((g, d))

    if not found:
        await msg.answer("✅ Нет висящих долётов.")
        return

    lines = ["⏳ <b>Висящие долёты:</b>\n"]
    for g, d in found:
        lines.append(
            f"#{d.id} — {d.from_user_id} → {d.to_user_id}, "
            f"${d.amount:,.2f} (группа «{g.name}»)"
        )
    await msg.answer("\n".join(lines))


# ---------------------------------------------------------------- /fix (ручное редактирование смены)

class FixShift(StatesGroup):
    waiting_shift_id = State()
    waiting_new_data = State()


@router.message(F.text == "/fix")
async def cmd_fix(
    msg: Message, state: FSMContext, groups_repo: GroupsRepository
) -> None:
    user_id = msg.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)
    if not (is_sa or my_groups):
        await msg.answer("Нет прав.")
        return

    await msg.answer(
        "Введите ID смены, которую хотите исправить.\n"
        "Найти ID можно в выгрузке или в отчёте."
    )
    await state.set_state(FixShift.waiting_shift_id)
    await state.update_data(is_sa=is_sa, my_group_ids=[g.id for g in my_groups])


@router.message(FixShift.waiting_shift_id, F.text)
async def fix_shift_id(
    msg: Message, state: FSMContext, repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    try:
        shift_id = int(msg.text.strip())
    except ValueError:
        await msg.reply("ID смены должен быть числом.")
        return

    shift = repo.get_shift(shift_id)
    if shift is None:
        await msg.reply("Смена не найдена.")
        return

    st = await state.get_data()
    if not st["is_sa"] and shift.group_id not in st["my_group_ids"]:
        await msg.reply("Нет прав на эту смену.")
        return

    account = groups_repo.get_account_by_id(shift.account_id)
    group = groups_repo.get_by_id(shift.group_id)

    text = (
        f"Смена #{shift.id}:\n"
        f"Аккаунт: {account.name if account else '?'}\n"
        f"Сотрудник: {shift.employee_id}\n"
        f"Статус: {shift.status.value}\n\n"
        f"Введите новые данные в формате:\n"
        f"<code>start_net end_net start_subs end_subs start_refs end_refs start_streams end_streams</code>\n"
        f"Например: <code>200.00 343.80 2.80 3.80 0 0 0 0</code>"
    )
    await msg.reply(text)
    await state.update_data(shift_id=shift_id)
    await state.set_state(FixShift.waiting_new_data)


@router.message(FixShift.waiting_new_data, F.text)
async def fix_shift_data(
    msg: Message, state: FSMContext, repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    parts = msg.text.strip().split()
    if len(parts) != 8:
        await msg.reply("Нужно 8 чисел. Пример: <code>200.00 343.80 2.80 3.80 0 0 0 0</code>")
        return

    try:
        vals = [Decimal(p.replace(",", ".")) for p in parts]
    except Exception:
        await msg.reply("Не удалось распарсить числа.")
        return

    start_net, end_net, start_subs, end_subs, start_refs, end_refs, start_streams, end_streams = vals

    st = await state.get_data()
    await state.clear()

    shift = repo.get_shift(st["shift_id"])
    if shift is None:
        await msg.reply("Смена не найдена.")
        return

    shift.start_net = start_net
    shift.end_net = end_net
    shift.start_subs_net = start_subs
    shift.end_subs_net = end_subs
    shift.start_refs_net = start_refs
    shift.end_refs_net = end_refs
    shift.start_streams_net = start_streams
    shift.end_streams_net = end_streams
    shift.edited_by = msg.from_user.id
    shift.edited_at = now_msk()

    repo.update_shift(shift)

    account = groups_repo.get_account_by_id(shift.account_id)
    group = groups_repo.get_by_id(shift.group_id)

    own = calc_own(shift)
    salary = calc_salary(shift, group.percent if group else 20)

    await msg.reply(
        f"✅ Смена #{shift.id} обновлена.\n"
        f"Новый own: ${own:,.2f}\n"
        f"Новая зарплата: ${salary:,.2f}"
    )