"""
Главное меню в ЛС.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, Message,
)

from app.config import now_msk
from app.keyboards.menu import *
from app.repository_groups import GroupsRepository
from app.repository_sqlite import SQLiteRepository
from app.services.reports import csv_for_employee, csv_for_teamlead, csv_for_all, csv_for_group
from app.handlers.period import _month_bounds, _day_bounds, _render_period, _half_month_bounds
from app.services.notifications import notify_group_changes

router = Router(name="menu")
router.message.filter(F.chat.type == ChatType.PRIVATE)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


# ---------------------------------------------------------------- хелперы

_LAST_INLINE_MSG: dict[int, int] = {}

@router.callback_query(F.data == "noop")
async def cb_noop(cb: CallbackQuery) -> None:
    await cb.answer()

def _role(groups_repo: GroupsRepository, user_id: int) -> tuple[bool, bool]:
    is_sa = groups_repo.is_superadmin(user_id)
    is_tl = bool(groups_repo.groups_for_admin(user_id))
    return is_sa, is_tl


async def _delete_message_safe(bot: Bot, chat_id: int, message_id: int) -> None:
    try:
        await bot.delete_message(chat_id, message_id)
    except Exception:
        pass


async def _delete_user_message(msg: Message) -> None:
    try:
        await msg.delete()
    except Exception:
        pass


async def _delete_last_inline(bot: Bot, user_id: int, chat_id: int) -> None:
    msg_id = _LAST_INLINE_MSG.pop(user_id, None)
    if msg_id is not None:
        await _delete_message_safe(bot, chat_id, msg_id)


async def send_inline(
    bot: Bot,
    chat_id: int,
    user_id: int,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> Message:
    """Удалить предыдущее inline-сообщение и отправить новое."""
    await _delete_last_inline(bot, user_id, chat_id)
    msg = await bot.send_message(chat_id, text, reply_markup=reply_markup)
    _LAST_INLINE_MSG[user_id] = msg.message_id
    return msg


# ---------------------------------------------------------------- /start

@router.message(Command("start"))
async def cmd_start_private(msg: Message, bot: Bot, groups_repo: GroupsRepository) -> None:
    await _delete_user_message(msg)
    await _delete_last_inline(bot, msg.from_user.id, msg.chat.id)
    is_sa, is_tl = _role(groups_repo, msg.from_user.id)
    await msg.answer(
        "Выберите действие:",
        reply_markup=main_reply_menu(is_sa, is_tl),
    )


# ---------------------------------------------------------------- сотрудник: reply

@router.message(F.text == "За день")
async def reply_emp_day(
    msg: Message, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    start, end = _day_bounds()
    await _render_period(msg, start, end, repo, groups_repo, "день")


@router.message(F.text == "За период")
async def reply_emp_period(
    msg: Message, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    start, end = _half_month_bounds()
    await _render_period(msg, start, end, repo, groups_repo, "период")


@router.message(F.text == "За месяц")
async def reply_emp_month(
    msg: Message, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    start, end = _month_bounds()
    await _render_period(msg, start, end, repo, groups_repo, "месяц")


@router.message(F.text == "Кастомная дата")
async def reply_emp_custom(msg: Message, bot: Bot, state: FSMContext) -> None:
    await _delete_user_message(msg)
    await send_inline(
        bot, msg.chat.id, msg.from_user.id,
        "Введите период в формате:\n"
        "<code>ДД.ММ.ГГГГ ДД.ММ.ГГГГ</code>\n"
        "Например: <code>12.12.2026 16.12.2026</code>",
    )
    await state.set_state(CustomPeriodFSM.waiting)


# ---------------------------------------------------------------- сотрудник: FSM кастом

class CustomPeriodFSM(StatesGroup):
    waiting = State()


@router.message(CustomPeriodFSM.waiting, F.text)
async def fsm_custom_period(
    msg: Message, bot: Bot, state: FSMContext,
    repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)

    parts = msg.text.strip().split()
    if len(parts) != 2:
        await send_inline(
            bot, msg.chat.id, msg.from_user.id,
            "❌ Нужно две даты через пробел. Пример: <code>12.12.2026 16.12.2026</code>",
        )
        return

    try:
        start = datetime.strptime(parts[0], "%d.%m.%Y")
        end = datetime.strptime(parts[1], "%d.%m.%Y").replace(
            hour=23, minute=59, second=59
        )
    except ValueError:
        await send_inline(
            bot, msg.chat.id, msg.from_user.id,
            "❌ Неверный формат даты. Пример: <code>12.12.2026 16.12.2026</code>",
        )
        return

    if start > end:
        await send_inline(
            bot, msg.chat.id, msg.from_user.id,
            "❌ Дата начала позже даты конца.",
        )
        return

    await state.clear()
    await _render_period(msg, start, end, repo, groups_repo, "кастомный период")


# ---------------------------------------------------------------- CSV сотрудника (по кнопке под отчётом)

@router.callback_query(F.data.startswith("menu:emp_csv:"))
async def cb_emp_csv(
    cb: CallbackQuery, bot: Bot,
    repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    # callback: menu:emp_csv:DD.MM.YYYY:DD.MM.YYYY
    parts = cb.data.split(":")
    if len(parts) != 4:
        await cb.answer("Ошибка.", show_alert=True)
        return
    try:
        start = datetime.strptime(parts[2], "%d.%m.%Y")
        end = datetime.strptime(parts[3], "%d.%m.%Y").replace(
            hour=23, minute=59, second=59
        )
    except ValueError:
        await cb.answer("Ошибка даты.", show_alert=True)
        return

    csv_text = csv_for_employee(
        repo, groups_repo,
        employee_id=cb.from_user.id,
        date_from=start, date_to=end,
    )
    await cb.message.answer_document(
        BufferedInputFile(
            csv_text.encode("utf-8"),
            filename=f"my_report_{start:%Y%m%d}_{end:%Y%m%d}.csv",
        )
    )
    await cb.answer("Файл отправлен.")

# ---------------------------------------------------------------- тимлид: висящие долёты

@router.message(F.text == "⏳ Висящие долёты")
async def reply_pending(
    msg: Message, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    await _show_pending_list(bot, msg.chat.id, msg.from_user.id, repo, groups_repo)


async def _show_pending_list(
    bot: Bot, chat_id: int, user_id: int,
    repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    if is_sa:
        groups = groups_repo.list_all()
    elif my_groups:
        groups = my_groups
    else:
        await send_inline(bot, chat_id, user_id, "Нет прав.")
        return

    found = []
    for g in groups:
        for d in repo.pending_dolets_for_group(g.id):
            found.append((g, d))

    if not found:
        await send_inline(bot, chat_id, user_id, "✅ Нет висящих долётов.")
        return

    dolet_ids = []
    labels = []
    for g, d in found:
        from_u = groups_repo.get_user(d.from_user_id)
        to_u = groups_repo.get_user(d.to_user_id)
        from_name = f"@{from_u.username}" if from_u and from_u.username else str(d.from_user_id)
        to_name = f"@{to_u.username}" if to_u and to_u.username else str(d.to_user_id)
        date_str = d.dolet_date.strftime("%d.%m.%Y %H:%M") if d.dolet_date else "—"
        label = f"#{d.id} | {g.name} | {from_name} → {to_name} | ${d.amount:,.2f} | {date_str}"
        dolet_ids.append(d.id)
        labels.append(label)

    kb = pending_list_kb(dolet_ids, labels)
    await send_inline(bot, chat_id, user_id, "⏳ Висящие долёты:", reply_markup=kb)


@router.callback_query(F.data == "menu:pending")
async def cb_pending_list(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    await cb.answer()
    await _show_pending_list(cb.bot, cb.message.chat.id, cb.from_user.id, repo, groups_repo)


@router.callback_query(F.data.startswith("menu:pending_item:"))
async def cb_pending_item(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    dolet_id = int(cb.data.split(":")[2])
    dolet = repo.get_dolet(dolet_id)
    if dolet is None:
        await cb.answer("Долёт не найден.", show_alert=True)
        return

    from_u = groups_repo.get_user(dolet.from_user_id)
    to_u = groups_repo.get_user(dolet.to_user_id)
    from_name = f"@{from_u.username}" if from_u and from_u.username else str(dolet.from_user_id)
    to_name = f"@{to_u.username}" if to_u and to_u.username else str(dolet.to_user_id)
    date_str = dolet.dolet_date.strftime("%d.%m.%Y %H:%M") if dolet.dolet_date else "—"

    text = (
        f"💸 <b>Долёт #{dolet.id}</b>\n\n"
        f"От: {from_name}\n"
        f"Кому: {to_name}\n"
        f"Сумма: ${dolet.amount:,.2f}\n"
        f"Дата: {date_str}\n"
        f"Статус: {dolet.status.value}"
    )

    kb = pending_item_kb(dolet.id)
    await send_inline(bot, cb.message.chat.id, cb.from_user.id, text, reply_markup=kb)
    await cb.answer()

# ---------------------------------------------------------------- тимлид: исправить смену

class FixShiftFSM(StatesGroup):
    waiting_data = State()


@router.message(F.text == "✏️ Исправить смену")
async def reply_fix(
    msg: Message, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    await _show_fix_list(bot, msg.chat.id, msg.from_user.id, repo, groups_repo)


async def _show_fix_list(
    bot: Bot, chat_id: int, user_id: int,
    repo: SQLiteRepository, groups_repo: GroupsRepository, page: int = 0
) -> None:
    from datetime import timedelta
    from app.models import ShiftStatus

    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    if not (is_sa or my_groups):
        await send_inline(bot, chat_id, user_id, "Нет прав.")
        return

    since = now_msk() - timedelta(days=7)
    all_shifts = repo.all_shifts()
    shifts = [
        s for s in all_shifts
        if s.start_at >= since
        and (is_sa or s.group_id in [g.id for g in my_groups])
    ]

    if not shifts:
        await send_inline(bot, chat_id, user_id, "Нет смен за последние 7 дней.")
        return

    shifts.sort(key=lambda s: s.start_at, reverse=True)

    items = []
    for s in shifts:
        group = groups_repo.get_by_id(s.group_id)
        account = groups_repo.get_account_by_id(s.account_id)
        user = groups_repo.get_user(s.employee_id)
        uname = f"@{user.username}" if user and user.username else str(s.employee_id)
        status = "🟢" if s.status == ShiftStatus.OPEN else "⚪"
        label = (
            f"{status} {s.start_at:%d.%m %H:%M} | "
            f"{group.name if group else '?'} | "
            f"{account.name if account else '?'} | {uname}"
        )
        items.append((s.id, label))

    kb = shift_list_kb(items, page = page)
    await send_inline(bot, chat_id, user_id, "📋 Смены за последние 7 дней:", reply_markup=kb)

@router.callback_query(F.data.startswith("menu:fix:page:"))
async def cb_fix_page(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    page = int(cb.data.split(":")[3])
    await _show_fix_list(bot, cb.message.chat.id, cb.from_user.id, repo, groups_repo, page=page)
    await cb.answer()

@router.callback_query(F.data == "menu:fix")
async def cb_fix_list(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    await cb.answer()
    await _show_fix_list(cb.bot, cb.message.chat.id, cb.from_user.id, repo, groups_repo)


@router.callback_query(F.data.startswith("menu:fix_shift:"))
async def cb_fix_shift(
    cb: CallbackQuery, bot: Bot, state: FSMContext,
    repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    shift_id = int(cb.data.split(":")[2])
    shift = repo.get_shift(shift_id)
    if shift is None:
        await cb.answer("Смена не найдена.", show_alert=True)
        return

    user_id = cb.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)
    if not is_sa and shift.group_id not in [g.id for g in my_groups]:
        await cb.answer("Нет прав на эту смену.", show_alert=True)
        return

    account = groups_repo.get_account_by_id(shift.account_id)
    group = groups_repo.get_by_id(shift.group_id)
    user = groups_repo.get_user(shift.employee_id)
    uname = f"@{user.username}" if user and user.username else str(shift.employee_id)

    text = (
        f"Смена #{shift.id}\n"
        f"Группа: {group.name if group else '?'}\n"
        f"Аккаунт: {account.name if account else '?'}\n"
        f"Сотрудник: {uname}\n"
        f"Дата: {shift.start_at:%d.%m.%Y %H:%M}\n\n"
        f"Текущие значения:\n"
        f"Касса при открытии = {shift.start_net}\n"
        f"Касса при закрытии = {shift.end_net}\n"
        f"Доход от подписок при открытии = {shift.start_subs_net}\n"
        f"Доход от подписок при закрытии = {shift.end_subs_net}\n"
        f"Доход от рефералов при открытии = {shift.start_refs_net}\n"
        f"Доход от рефералов при закрытии = {shift.end_refs_net}\n"
        f"Доход от стримов при открытии = {shift.start_streams_net}\n"
        f"Доход от стримов при закрытии = {shift.end_streams_net}\n\n"
        f"Введите 8 значений:\n"
        f"<code>Касса при открытии|Касса при закрытии|"
        "Доход от подписок при открытии|Доход от подписок при закрытии|Доход от рефералов при открытии|"
        "Доход от рефералов при закрытии|Доход от стримов при открытии|Доход от стримов при закрытии</code>\n"
        f"Например: <code>200.00 343.80 2.80 3.80 0 0 0 0</code>"
    )
    await send_inline(bot, cb.message.chat.id, cb.from_user.id, text, reply_markup=fix_shift_kb(shift.id))
    await state.update_data(shift_id=shift_id)
    await state.set_state(FixShiftFSM.waiting_data)
    await cb.answer()


@router.message(FixShiftFSM.waiting_data, F.text)
async def fsm_fix_data(
    msg: Message, bot: Bot, state: FSMContext,
    repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)

    user_id = msg.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    parts = msg.text.strip().split()
    if len(parts) != 8:
        await send_inline(
            bot, msg.chat.id, user_id,
            "❌ Нужно 8 значений: <code>Касса при открытии|Касса при закрытии|"
            "Доход от подписок при открытии|Доход от подписок при закрытии|Доход от рефералов при открытии|"
            "Доход от рефералов при закрытии|Доход от стримов при открытии|Доход от стримов при закрытии</code>",
        )
        return

    try:
        vals = [Decimal(p.replace(",", ".")) for p in parts]
    except Exception:
        await send_inline(bot, msg.chat.id, user_id, "❌ Не удалось распарсить.")
        return

    st = await state.get_data()
    await state.clear()
    shift = repo.get_shift(st["shift_id"])
    if shift is None:
        await send_inline(bot, msg.chat.id, user_id, f"❌ Смена #{st['shift_id']} не найдена.")
        return

    if not is_sa and shift.group_id not in [g.id for g in my_groups]:
        await send_inline(bot, msg.chat.id, user_id, "❌ Нет прав на эту смену.")
        return

    (start_net, end_net, start_subs, end_subs, start_refs, end_refs, start_streams, end_streams) = vals

    shift.start_net = start_net
    shift.end_net = end_net
    shift.start_subs_net = start_subs
    shift.end_subs_net = end_subs
    shift.start_refs_net = start_refs
    shift.end_refs_net = end_refs
    shift.start_streams_net = start_streams
    shift.end_streams_net = end_streams
    shift.edited_by = user_id
    shift.edited_at = now_msk()

    repo.update_shift(shift)
    await state.clear()

    await send_inline(
        bot, msg.chat.id, user_id,
        f"✅ Смена #{shift.id} обновлена.",
    )

# ---------------------------------------------------------------- тимлид: отчёты

@router.callback_query(F.data == "menu:tl_reports")
async def cb_tl_reports(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id,
        "Отчёты:",
        reply_markup=teamlead_reports_submenu(),
    )
    await cb.answer()


@router.callback_query(F.data == "menu:tl_reports_shifts")
async def cb_tl_reports_shifts(
    cb: CallbackQuery, bot: Bot,
) -> None:
    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id,
        "По моим сменам:",
        reply_markup=teamlead_shifts_submenu(),
    )
    await cb.answer()


@router.callback_query(F.data == "menu:tl_reports_groups")
async def cb_tl_reports_groups(
    cb: CallbackQuery, bot: Bot,
) -> None:
    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id,
        "По моим группам:",
        reply_markup=teamlead_groups_submenu(),
    )
    await cb.answer()


# --- Отчёты по моим сменам (как у сотрудника)

@router.callback_query(F.data == "menu:tl_shift_day")
async def cb_tl_shift_day(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    start, end = _day_bounds()
    await _render_period(cb.message, start, end, repo, groups_repo, "день")
    await cb.answer()


@router.callback_query(F.data == "menu:tl_shift_period")
async def cb_tl_shift_period(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    start, end = _half_month_bounds()
    await _render_period(cb.message, start, end, repo, groups_repo, "период")
    await cb.answer()


@router.callback_query(F.data == "menu:tl_shift_month")
async def cb_tl_shift_month(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    start, end = _month_bounds()
    await _render_period(cb.message, start, end, repo, groups_repo, "месяц")
    await cb.answer()


@router.callback_query(F.data == "menu:tl_shift_custom")
async def cb_tl_shift_custom(
    cb: CallbackQuery, bot: Bot, state: FSMContext,
) -> None:
    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id,
        "Введите период в формате:\n"
        "<code>ДД.ММ.ГГГГ ДД.ММ.ГГГГ</code>\n"
        "Например: <code>12.12.2026 16.12.2026</code>",
    )
    await state.set_state(CustomPeriodFSM.waiting)
    await cb.answer()


# --- Отчёты по моим группам

@router.callback_query(F.data == "menu:tl_reports_group")
async def cb_tl_reports_group(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    my_groups = groups_repo.groups_for_admin(cb.from_user.id)
    if not my_groups:
        await cb.answer("Нет групп.", show_alert=True)
        return

    items = [(g.id, g.name or str(g.chat_id)) for g in my_groups]
    kb = group_list_kb(items, page=0, prefix="menu:tl_reports_group", back="menu:tl_reports")
    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id,
        "Выберите группу для отчёта:",
        reply_markup=kb,
    )
    await cb.answer()

@router.callback_query(F.data.startswith("menu:tl_reports_group:page:"))
async def cb_tl_reports_group_page(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    page = int(cb.data.split(":")[3])
    my_groups = groups_repo.groups_for_admin(cb.from_user.id)
    if not my_groups:
        await cb.answer("Нет групп.", show_alert=True)
        return
    items = [(g.id, g.name or str(g.chat_id)) for g in my_groups]
    kb = group_list_kb(items, page=page, prefix="menu:tl_reports_group", back="menu:tl_reports")
    await send_inline(bot, cb.message.chat.id, cb.from_user.id, "Выберите группу для отчёта:", reply_markup=kb)
    await cb.answer()

@router.callback_query(F.data.startswith("menu:tl_reports_group:"))
async def cb_tl_reports_group_export(
    cb: CallbackQuery, bot: Bot,
    repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    group_id = int(cb.data.split(":")[2])
    user_id = cb.from_user.id

    if not groups_repo.is_group_admin(group_id, user_id) and not groups_repo.is_superadmin(user_id):
        await cb.answer("Нет прав.", show_alert=True)
        return

    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    start, end = _month_bounds()
    csv_text = csv_for_group(
        repo, groups_repo,
        group_id=group_id,
        date_from=start, date_to=end,
    )
    await cb.message.answer_document(
        BufferedInputFile(
            csv_text.encode("utf-8"),
            filename=f"{group.name or group.chat_id}_{now_msk():%Y%m}.csv",
        )
    )
    await cb.answer("Файл отправлен.")


@router.callback_query(F.data == "menu:tl_reports_all")
async def cb_tl_reports_all(
    cb: CallbackQuery, bot: Bot,
    repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    my_groups = groups_repo.groups_for_admin(cb.from_user.id)
    if not my_groups:
        await cb.answer("Нет групп.", show_alert=True)
        return

    start, end = _month_bounds()
    csv_text = csv_for_teamlead(
        repo, groups_repo,
        group_ids=[g.id for g in my_groups],
        date_from=start, date_to=end,
    )
    await cb.message.answer_document(
        BufferedInputFile(
            csv_text.encode("utf-8"),
            filename=f"my_groups_{now_msk():%Y%m}.csv",
        )
    )
    await cb.answer("Файл отправлен.")

# ---------------------------------------------------------------- супер-админ: группы

@router.message(F.text == "📋 Группы")
async def reply_groups(
    msg: Message, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    if not groups_repo.is_superadmin(msg.from_user.id):
        return
    await _show_sa_groups_list(bot, msg.chat.id, msg.from_user.id, groups_repo)


async def _show_sa_groups_list(bot, chat_id, user_id, groups_repo, page: int = 0):
    groups = [g for g in groups_repo.list_all() if not g.rejected]
    if not groups:
        await send_inline(bot, chat_id, user_id, "Групп нет.")
        return

    items = []
    for g in groups:
        admins = groups_repo.list_group_admins(g.id)
        tl_names = []
        for a in admins:
            u = groups_repo.get_user(a.user_id)
            tl_names.append(f"@{u.username}" if u and u.username else str(a.user_id))
        tl = ", ".join(tl_names) if tl_names else "[Пусто]"
        label = f"{g.name or g.chat_id} ({g.percent}%) — {tl}"
        items.append((g.id, label))

    kb = sa_groups_list_kb(items, page=page)
    await send_inline(bot, chat_id, user_id, "📋 Выберите группу:", reply_markup=kb)

@router.callback_query(F.data.startswith("menu:sa_groups:page:"))
async def cb_sa_groups_page(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    page = int(cb.data.split(":")[3])
    await _show_sa_groups_list(bot, cb.message.chat.id, cb.from_user.id, groups_repo, page=page)
    await cb.answer()

@router.callback_query(F.data == "menu:sa_groups")
async def cb_sa_groups(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await _show_sa_groups_list(bot, cb.message.chat.id, cb.from_user.id, groups_repo)
    await cb.answer()


@router.callback_query(F.data.startswith("menu:sa_group:"))
async def cb_sa_group(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    group_id = int(cb.data.split(":")[2])
    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    admins = groups_repo.list_group_admins(group.id)
    tl_names = []
    for a in admins:
        u = groups_repo.get_user(a.user_id)
        tl_names.append(f"@{u.username}" if u and u.username else str(a.user_id))
    tl = ", ".join(tl_names) if tl_names else "—"

    text = (
        f"📋 <b>Группа «{group.name or group.chat_id}»</b>\n\n"
        f"Процент: {group.percent}%\n"
        f"Тимлид: {tl}"
    )
    kb = superadmin_group_item_kb(group.id)
    await send_inline(bot, cb.message.chat.id, cb.from_user.id, text, reply_markup=kb)
    await cb.answer()


# --- Поменять имя

class SaGroupRenameFSM(StatesGroup):
    waiting = State()


@router.callback_query(F.data.startswith("menu:sa_group_rename:"))
async def cb_sa_group_rename(
    cb: CallbackQuery, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    group_id = int(cb.data.split(":")[2])
    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id,
        f"Введите <b>новое имя</b> для группы «{group.name}»:\n"
        f"Без пробелов. Например: <code>КомандаА</code>",
    )
    await state.update_data(group_id=group_id)
    await state.set_state(SaGroupRenameFSM.waiting)
    await cb.answer()


@router.message(SaGroupRenameFSM.waiting, F.text)
async def fsm_sa_group_rename(
    msg: Message, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    new_name = msg.text.strip()
    if " " in new_name:
        await send_inline(bot, msg.chat.id, msg.from_user.id, "❌ Имя не должно содержать пробелы.")
        return

    st = await state.get_data()
    await state.clear()
    group = groups_repo.get_by_id(st["group_id"])
    if group is None:
        await send_inline(bot, msg.chat.id, msg.from_user.id, "❌ Группа не найдена.")
        return

    existing = groups_repo.get_by_name(new_name)
    if existing and existing.id != group.id:
        await send_inline(bot, msg.chat.id, msg.from_user.id, f"❌ Группа «{new_name}» уже существует.")
        return

    old_name = group.name
    groups_repo.rename_group(group.id, new_name)
    group = groups_repo.get_by_id(group.id)

    await send_inline(bot, msg.chat.id, msg.from_user.id, f"✅ Группа переименована: «{old_name}» → «{new_name}».")
    await notify_group_changes(
        bot, groups_repo, group,
        f"Имя изменено: «{old_name}» → «{new_name}»",
        msg.from_user.id,
    )


# --- Поменять процент

class SaGroupPercentFSM(StatesGroup):
    waiting = State()


@router.callback_query(F.data.startswith("menu:sa_group_percent:"))
async def cb_sa_group_percent(
    cb: CallbackQuery, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    group_id = int(cb.data.split(":")[2])
    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id,
        f"Введите <b>процент</b> и <b>дату</b> для группы «{group.name}»:\n"
        f"Формат: <code>процент дата</code>\n"
        f"Например: <code>25 20.12.2026</code>\n\n"
        f"Процент применится с 00:00 указанной даты (МСК).",
    )
    await state.update_data(group_id=group_id)
    await state.set_state(SaGroupPercentFSM.waiting)
    await cb.answer()


@router.message(SaGroupPercentFSM.waiting, F.text)
async def fsm_sa_group_percent(
    msg: Message, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    parts = msg.text.strip().split()
    if len(parts) != 2:
        await send_inline(bot, msg.chat.id, msg.from_user.id, "❌ Нужно два аргумента: процент и дата. Пример: <code>25 20.12.2026</code>")
        return

    try:
        percent = int(parts[0])
        from datetime import datetime as _dt
        date = _dt.strptime(parts[1], "%d.%m.%Y")
    except ValueError:
        await send_inline(bot, msg.chat.id, msg.from_user.id, "❌ Неверный формат. Пример: <code>25 20.12.2026</code>")
        return

    if not (0 <= percent <= 100):
        await send_inline(bot, msg.chat.id, msg.from_user.id, "❌ Процент от 0 до 100.")
        return

    st = await state.get_data()
    await state.clear()
    group = groups_repo.get_by_id(st["group_id"])
    if group is None:
        await send_inline(bot, msg.chat.id, msg.from_user.id, "❌ Группа не найдена.")
        return

    groups_repo.set_next_percent(group.id, percent, date)
    await send_inline(
        bot, msg.chat.id, msg.from_user.id,
        f"✅ С {date:%d.%m.%Y} 00:00 (МСК) процент для «{group.name}» будет {percent}%.",
    )
    await notify_group_changes(
        bot, groups_repo, group,
        f"Процент изменён на {percent}% с {date:%d.%m.%Y}",
        msg.from_user.id,
    )


# --- Добавить/убрать тимлида (через группу)

class SaTlFSM(StatesGroup):
    add = State()
    remove = State()


@router.callback_query(F.data.startswith("menu:sa_group_tl_add:"))
async def cb_sa_group_tl_add(
    cb: CallbackQuery, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    group_id = int(cb.data.split(":")[2])
    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id,
        f"Введите <b>@username</b> тимлида для группы «{group.name}»:\n"
        f"Например: <code>@ivan</code>",
    )
    await state.update_data(group_id=group_id)
    await state.set_state(SaTlFSM.add)
    await cb.answer()


@router.message(SaTlFSM.add, F.text)
async def fsm_sa_tl_add(
    msg: Message, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    username = msg.text.strip().lstrip("@")
    user = groups_repo.get_user_by_username(username)
    if user is None:
        await send_inline(bot, msg.chat.id, msg.from_user.id, f"❌ Пользователь @{username} не найден.\nПопросите его написать боту любое сообщение.")
        return

    st = await state.get_data()
    await state.clear()
    group = groups_repo.get_by_id(st["group_id"])
    if group is None:
        await send_inline(bot, msg.chat.id, msg.from_user.id, "❌ Группа не найдена.")
        return

    groups_repo.add_group_admin(group.id, user_id=user.user_id, added_by=msg.from_user.id)
    await send_inline(bot, msg.chat.id, msg.from_user.id, f"✅ @{username} назначен тимлидом группы «{group.name}».")
    await notify_group_changes(
        bot, groups_repo, group,
        f"Тимлид назначен: @{username}",
        msg.from_user.id,
    )


@router.callback_query(F.data.startswith("menu:sa_group_tl_remove:"))
async def cb_sa_group_tl_remove(
    cb: CallbackQuery, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    group_id = int(cb.data.split(":")[2])
    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id,
        f"Введите <b>@username</b> тимлида, которого нужно снять с группы «{group.name}»:\n"
        f"Например: <code>@ivan</code>",
    )
    await state.update_data(group_id=group_id)
    await state.set_state(SaTlFSM.remove)
    await cb.answer()


@router.message(SaTlFSM.remove, F.text)
async def fsm_sa_tl_remove(
    msg: Message, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    username = msg.text.strip().lstrip("@")
    user = groups_repo.get_user_by_username(username)
    if user is None:
        await send_inline(bot, msg.chat.id, msg.from_user.id, f"❌ Пользователь @{username} не найден.")
        return

    st = await state.get_data()
    await state.clear()
    group = groups_repo.get_by_id(st["group_id"])
    if group is None:
        await send_inline(bot, msg.chat.id, msg.from_user.id, "❌ Группа не найдена.")
        return

    if groups_repo.remove_group_admin(group.id, user.user_id):
        await send_inline(bot, msg.chat.id, msg.from_user.id, f"✅ @{username} больше не тимлид группы «{group.name}».")
    else:
        await send_inline(bot, msg.chat.id, msg.from_user.id,f"@{username} не был тимлидом в этой группе.")
    await notify_group_changes(
        bot, groups_repo, group,
        f"Тимлид снят: @{username}",
        msg.from_user.id,
    )


# ---------------------------------------------------------------- супер-админ: тимлиды

@router.message(F.text == "👔 Тимлиды")
async def reply_teamleads(
    msg: Message, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    if not groups_repo.is_superadmin(msg.from_user.id):
        return
    await _show_sa_teamleads(bot, msg.chat.id, msg.from_user.id, groups_repo)


async def _show_sa_teamleads(
    bot: Bot, chat_id: int, user_id: int, groups_repo: GroupsRepository, page: int = 0
) -> None:
    groups = [g for g in groups_repo.list_all() if not g.rejected]
    if not groups:
        await send_inline(bot, chat_id, user_id, "Групп нет.")
        return

    items = []
    for g in groups:
        admins = groups_repo.list_group_admins(g.id)
        tl_names = []
        for a in admins:
            u = groups_repo.get_user(a.user_id)
            tl_names.append(f"@{u.username}" if u and u.username else str(a.user_id))
        tl = ", ".join(tl_names) if tl_names else "[Пусто]"
        label = f"{g.name or g.chat_id} ({g.percent}%) — {tl}"
        items.append((g.id, label))

    kb = sa_teamleads_list_kb(items, page=page)
    await send_inline(bot, chat_id, user_id, "👔 Выберите группу:", reply_markup=kb)

@router.callback_query(F.data.startswith("menu:sa_teamleads:page:"))
async def cb_sa_teamleads_page(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    page = int(cb.data.split(":")[3])
    await _show_sa_teamleads(bot, cb.message.chat.id, cb.from_user.id, groups_repo, page=page)
    await cb.answer()

@router.callback_query(F.data == "menu:sa_teamleads")
async def cb_sa_teamleads(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    await _show_sa_teamleads(bot, cb.message.chat.id, cb.from_user.id, groups_repo)
    await cb.answer()


@router.callback_query(F.data.startswith("menu:sa_tl_group:"))
async def cb_sa_tl_group(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    group_id = int(cb.data.split(":")[2])
    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    admins = groups_repo.list_group_admins(group.id)
    tl_names = []
    for a in admins:
        u = groups_repo.get_user(a.user_id)
        tl_names.append(f"@{u.username}" if u and u.username else str(a.user_id))
    tl = ", ".join(tl_names) if tl_names else "—"

    text = (
        f"👔 <b>Группа «{group.name or group.chat_id}»</b>\n\n"
        f"Тимлид: {tl}"
    )
    kb = superadmin_tl_item_kb(group.id)
    await send_inline(bot, cb.message.chat.id, cb.from_user.id, text, reply_markup=kb)
    await cb.answer()


# ---------------------------------------------------------------- супер-админ: супер-админы

@router.message(F.text == "👑 Супер-админы")
async def reply_superadmins(
    msg: Message, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    if not groups_repo.is_superadmin(msg.from_user.id):
        return

    admins = groups_repo.list_superadmins()
    lines = ["👑 <b>Супер-админы:</b>\n"]
    for sa in admins:
        u = groups_repo.get_user(sa.user_id)
        uname = f"@{u.username}" if u and u.username else str(sa.user_id)
        lines.append(f"• {uname}")

    await send_inline(
        bot, msg.chat.id, msg.from_user.id,
        "\n".join(lines),
        reply_markup=superadmin_sa_submenu(),
    )


class SaSaFSM(StatesGroup):
    add = State()
    remove = State()


@router.callback_query(F.data == "menu:sa_sa_add")
async def cb_sa_sa_add(
    cb: CallbackQuery, bot: Bot, state: FSMContext,
) -> None:
    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id, "Введите <b>@username</b> нового супер-админа:\nНапример: <code>@ivan</code>",
    )
    await state.set_state(SaSaFSM.add)
    await cb.answer()


@router.message(SaSaFSM.add, F.text)
async def fsm_sa_sa_add(
    msg: Message, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    username = msg.text.strip().lstrip("@")
    user = groups_repo.get_user_by_username(username)
    if user is None:
        await send_inline(bot, msg.chat.id, msg.from_user.id, f"❌ Пользователь @{username} не найден.")
        return

    groups_repo.add_superadmin(user.user_id, added_by=msg.from_user.id)
    await state.clear()
    await send_inline(bot, msg.chat.id, msg.from_user.id, f"✅ @{username} назначен супер-админом.")


@router.callback_query(F.data == "menu:sa_sa_remove")
async def cb_sa_sa_remove(
    cb: CallbackQuery, bot: Bot, state: FSMContext,
) -> None:
    await send_inline(
        bot, cb.message.chat.id, cb.from_user.id, "Введите <b>@username</b> супер-админа, которого нужно снять:\nНапример: <code>@ivan</code>",
    )
    await state.set_state(SaSaFSM.remove)
    await cb.answer()


@router.message(SaSaFSM.remove, F.text)
async def fsm_sa_sa_remove(
    msg: Message, bot: Bot, state: FSMContext, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    if not groups_repo.is_superadmin(msg.from_user.id):
        await state.clear()
        return

    username = msg.text.strip().lstrip("@")
    user = groups_repo.get_user_by_username(username)
    if user is None:
        await send_inline(bot, msg.chat.id, msg.from_user.id, f"❌ Пользователь @{username} не найден.")
        return

    if groups_repo.remove_superadmin(user.user_id):
        await send_inline(bot, msg.chat.id, msg.from_user.id, f"✅ @{username} больше не супер-админ.")
    else:
        await send_inline(bot, msg.chat.id, msg.from_user.id, f"@{username} не был супер-админом.")
    await state.clear()


# ---------------------------------------------------------------- супер-админ: отчёты

@router.message(F.text == "📊 Отчёты")
async def reply_reports(
    msg: Message, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    await _delete_user_message(msg)
    is_sa, is_tl = _role(groups_repo, msg.from_user.id)

    if is_sa:
        await send_inline(
            bot, msg.chat.id, msg.from_user.id,
            "Отчёты:",
            reply_markup=superadmin_reports_submenu(),
        )
    elif is_tl:
        await send_inline(
            bot, msg.chat.id, msg.from_user.id,
            "Отчёты:",
            reply_markup=teamlead_reports_submenu(),
        )
    else:
        await send_inline(bot, msg.chat.id, msg.from_user.id, "Нет прав.")


@router.callback_query(F.data == "menu:sa_reports_group")
async def cb_sa_reports_group(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    groups = [g for g in groups_repo.list_all() if not g.rejected]
    if not groups:
        await cb.answer("Групп нет.", show_alert=True)
        return

    items = []
    for g in groups:
        admins = groups_repo.list_group_admins(g.id)
        tl_names = []
        for a in admins:
            u = groups_repo.get_user(a.user_id)
            tl_names.append(f"@{u.username}" if u and u.username else str(a.user_id))
        tl = ", ".join(tl_names) if tl_names else "[Пусто]"
        label = f"{g.name or g.chat_id} ({g.percent}%) — {tl}"
        items.append((g.id, label))

    kb = sa_reports_group_kb(items, page=0)
    await send_inline(bot, cb.message.chat.id, cb.from_user.id, "Выберите группу для отчёта:", reply_markup=kb)
    await cb.answer()

@router.callback_query(F.data.startswith("menu:sa_reports_group_kb:page:"))
async def cb_sa_reports_group_page(
    cb: CallbackQuery, bot: Bot, groups_repo: GroupsRepository,
) -> None:
    page = int(cb.data.split(":")[3])
    groups = groups_repo.list_all()
    if not groups:
        await cb.answer("Нет групп.", show_alert=True)
        return
    items = [(g.id, g.name or str(g.chat_id)) for g in groups]
    kb = group_list_kb(items, page=page, prefix="menu:tl_reports_group", back="menu:tl_reports")
    await send_inline(bot, cb.message.chat.id, cb.from_user.id, "Выберите группу для отчёта:", reply_markup=kb)
    await cb.answer()

@router.callback_query(F.data.startswith("menu:sa_reports_group:"))
async def cb_sa_reports_group_export(
    cb: CallbackQuery, bot: Bot,
    repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    group_id = int(cb.data.split(":")[2])
    group = groups_repo.get_by_id(group_id)
    if group is None:
        await cb.answer("Группа не найдена.", show_alert=True)
        return

    start, end = _month_bounds()
    csv_text = csv_for_group(
        repo, groups_repo,
        group_id=group_id,
        date_from=start, date_to=end,
    )
    await cb.message.answer_document(
        BufferedInputFile(
            csv_text.encode("utf-8"),
            filename=f"{group.name or group.chat_id}_{now_msk():%Y%m}.csv",
        )
    )
    await cb.answer("Файл отправлен.")


@router.callback_query(F.data == "menu:sa_reports_all")
async def cb_sa_reports_all(
    cb: CallbackQuery, bot: Bot,
    repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    if not groups_repo.is_superadmin(cb.from_user.id):
        await cb.answer("Нет прав.", show_alert=True)
        return
    start, end = _month_bounds()
    csv_text = csv_for_all(repo, groups_repo, date_from=start, date_to=end)
    await cb.message.answer_document(
        BufferedInputFile(
            csv_text.encode("utf-8"),
            filename=f"all_groups_{now_msk():%Y%m}.csv",
        )
    )
    await cb.answer("Файл отправлен.")