"""
Хендлер /dolet <acc> + фото скрина долёта.

Поток:
    1. OCR скрина -> дата, время, сумма (НЕТТО).
    2. Поиск смены по времени (from_shift_id).
    3. Создание Dolet(status=pending).
    4. Уведомление тимлида (ЛС, кнопки) + дублирование в группу.

Если OCR не справился — уведомить тимлида, попросить ввести вручную.
"""
from __future__ import annotations

import re
import tempfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)

from app.config import now_msk
from app.models import Group
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.services.ocr_dolet import extract_dolet
from app.services.dolets import find_shift_by_time, create_dolet, approve_dolet, reject_dolet
from app.repository import ShiftError

from app.models import Dolet, DoletStatus
from decimal import Decimal, InvalidOperation

router = Router(name="dolet")


DOLET_CMD_RE = re.compile(r"^/dolet\s+(?P<acc>\S+)", re.IGNORECASE)


class ManualDolet(StatesGroup):
    waiting_data = State()      # тимлид вводит дата, от кого, кому, сколько


@router.message(F.photo, F.caption.regexp(DOLET_CMD_RE))
async def on_dolet_photo(
    msg: Message,
    bot: Bot,
    repo: SQLiteRepository,
    state: FSMContext,
    groups_repo: GroupsRepository,
    group: Group,
) -> None:
    m = DOLET_CMD_RE.match(msg.caption)
    acc_name = m["acc"].strip().lower()

    account = groups_repo.get_account(group.id, acc_name)
    if account is None:
        await msg.reply(f"❌ Аккаунт «{acc_name}» не найден в группе.")
        return

    # Скачиваем
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        await bot.download(msg.photo[-1], destination=tmp_path)
        result = await _ocr_dolet(tmp_path)

        if result is None:
            # OCR не справился → уведомить тимлида, попросить вручную
            await _notify_ocr_failed(
                bot, groups_repo, group, msg, acc_name, account.id,
                state=state, screenshot_id=msg.photo[-1].file_id,
            )
            return

        dolet_date = result["dolet_date"]
        amount = result["amount"]

        # Ищем смену по времени
        found = find_shift_by_time(
            repo,
            group_id=group.id,
            account_id=account.id,
            moment=dolet_date,
        )

        if found is None:
            await _notify_shift_not_found(
                bot, groups_repo, group, msg, acc_name, dolet_date, amount,
            )
            return

        # Создаём долёт
                # Создаём долёт
        dolet = create_dolet(
            repo, groups_repo,
            group_id=group.id,
            account_id=account.id,
            from_user_id=found.employee_id,
            to_user_id=msg.from_user.id,
            from_shift_id=found.id,
            amount=amount,
            dolet_date=dolet_date,
            screenshot_id=msg.photo[-1].file_id,
        )

        # Проверяем, найдена ли смена получателя
        if dolet.to_shift_id is None:
            await _notify_no_receiver_shift(
                bot, groups_repo, group, dolet, msg.from_user.id,
            )
        else:
            await _send_approval(
                bot, groups_repo, dolet, group, msg.from_user.id,
                found.employee_id, acc_name, dolet_date,
            )

        await _send_approval(
            bot, groups_repo, dolet, group, msg.from_user.id,
            found.employee_id, acc_name, dolet_date,
        )

    finally:
        tmp_path.unlink(missing_ok=True)

async def _notify_no_receiver_shift(
    bot: Bot, groups_repo: GroupsRepository, group: Group,
    dolet, to_user_id: int,
) -> None:
    admins = groups_repo.list_group_admins(group.id)
    to_user = groups_repo.get_user(to_user_id)
    to_uname = f"@{to_user.username}" if to_user and to_user.username else str(to_user_id)

    text = (
        f"⚠️ <b>Долёт создан, но смена получателя не найдена</b>\n\n"
        f"Долёт #{dolet.id} на ${dolet.amount:,.2f}\n"
        f"Получатель: {to_uname}\n"
        f"Дата: {dolet.dolet_date:%d.%m.%Y %H:%M}\n\n"
        f"У получателя нет смены на этом аккаунте в периоде. "
        f"Обработайте вручную (например, создайте пустую смену)."
    )
    for a in admins:
        try:
            await bot.send_message(a.user_id, text)
        except Exception:
            continue

async def _ocr_dolet(path: Path) -> dict | None:
    """OCR в отдельном потоке, чтобы не блокировать event loop."""
    import asyncio
    return await asyncio.to_thread(extract_dolet, path)


# ---------------------------------------------------------------- уведомления

async def _notify_ocr_failed(
    bot: Bot, groups_repo: GroupsRepository, group: Group,
    msg: Message, acc_name: str, account_id: int,
    state: FSMContext, screenshot_id: str | None,
) -> None:
    """OCR не справился — просим тимлида ввести вручную."""
    admins = groups_repo.list_group_admins(group.id)
    if not admins:
        await msg.reply("❌ Тимлидов нет. Долёт не может быть обработан.")
        return

    # Сохраняем state — тимлид будет вводить данные
    await state.update_data(
        group_id=group.id,
        account_id=account_id,
        acc_name=acc_name,
        screenshot_id=screenshot_id,
    )
    await state.set_state(ManualDoletFSM.waiting_data)

    text = (
        f"⚠️ <b>OCR не распарсил долёт</b>\n\n"
        f"Группа: {group.name}\n"
        f"Аккаунт: {acc_name}\n"
        f"От: @{msg.from_user.username or msg.from_user.id}\n\n"
        f"Введите вручную:\n"
        f"<code>дата время от кому сумма</code>\n"
        f"Например: <code>30.11.2026 19:46 @petr @ivan 24.00</code>"
    )
    for a in admins:
        try:
            await bot.send_message(a.user_id, text)
        except Exception:
            continue

    await msg.reply(
        "⚠️ Не удалось распознать скрин. Тимлид получил уведомление "
        "и введёт данные вручную."
    )


async def _notify_shift_not_found(
    bot: Bot, groups_repo: GroupsRepository, group: Group,
    msg: Message, acc_name: str, dolet_date: datetime, amount: Decimal,
) -> None:
    admins = groups_repo.list_group_admins(group.id)
    if not admins:
        await msg.reply("❌ Тимлидов нет. Долёт не может быть обработан.")
        return

    text = (
        f"⚠️ <b>Смена для долёта не найдена</b>\n\n"
        f"Группа: {group.name}\n"
        f"Аккаунт: {acc_name}\n"
        f"Время долёта: {dolet_date:%d.%m.%Y %H:%M} (МСК)\n"
        f"Сумма: ${amount:,.2f}\n"
        f"От: @{msg.from_user.username or msg.from_user.id}\n\n"
        f"Никто не работал в это время на этом аккаунте. "
        f"Обработайте вручную (например, /fix)."
    )
    for a in admins:
        try:
            await bot.send_message(a.user_id, text)
        except Exception:
            continue

    await msg.reply(
        "⚠️ Смена для долёта не найдена. Тимлид получил уведомление."
    )


async def _send_approval(
    bot: Bot, groups_repo: GroupsRepository, dolet,
    group: Group, to_user_id: int, from_user_id: int,
    acc_name: str, dolet_date: datetime,
) -> None:
    from_user = groups_repo.get_user(from_user_id)
    to_user = groups_repo.get_user(to_user_id)
    from_uname = f"@{from_user.username}" if from_user and from_user.username else str(from_user_id)
    to_uname = f"@{to_user.username}" if to_user and to_user.username else str(to_user_id)

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Апрувить", callback_data=f"approve_dolet:{dolet.id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject_dolet:{dolet.id}"),
    ]])

    text = (
        f"💸 <b>Долёт на ${dolet.amount:,.2f}</b>\n\n"
        f"Дата: {dolet_date:%d.%m.%Y %H:%M} (МСК)\n"
        f"Из смены: {from_uname} (аккаунт {acc_name})\n"
        f"Кому: {to_uname}\n\n"
        f"Подтвердить?"
    )

    admins = groups_repo.list_group_admins(group.id)
    for a in admins:
        try:
            await bot.send_message(a.user_id, text, reply_markup=kb)
        except Exception:
            continue

    # Дублируем в группу без кнопок
    try:
        await bot.send_message(group.chat_id, text)
    except Exception:
        pass


# ---------------------------------------------------------------- approve/reject

@router.callback_query(F.data.startswith("approve_dolet:"))
async def cb_approve_dolet(
    cb: CallbackQuery, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    dolet_id = int(cb.data.split(":", 1)[1])
    dolet = repo.get_dolet(dolet_id)
    if dolet is None:
        await cb.answer("Долёт не найден.", show_alert=True)
        return

    is_admin = groups_repo.is_group_admin(dolet.group_id, cb.from_user.id)
    is_sa = groups_repo.is_superadmin(cb.from_user.id)
    if not (is_admin or is_sa):
        await cb.answer("Нет прав.", show_alert=True)
        return

    try:
        approve_dolet(repo, dolet_id=dolet_id, approved_by=cb.from_user.id)
    except ShiftError as e:
        await cb.answer(str(e), show_alert=True)
        return

    await cb.message.edit_text(
        f"✅ Долёт на ${dolet.amount:,.2f} подтверждён "
        f"(@{cb.from_user.username or cb.from_user.id})."
    )
    await cb.answer("Подтверждено.")


@router.callback_query(F.data.startswith("reject_dolet:"))
async def cb_reject_dolet(
    cb: CallbackQuery, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    dolet_id = int(cb.data.split(":", 1)[1])
    dolet = repo.get_dolet(dolet_id)
    if dolet is None:
        await cb.answer("Долёт не найден.", show_alert=True)
        return

    is_admin = groups_repo.is_group_admin(dolet.group_id, cb.from_user.id)
    is_sa = groups_repo.is_superadmin(cb.from_user.id)
    if not (is_admin or is_sa):
        await cb.answer("Нет прав.", show_alert=True)
        return

    try:
        reject_dolet(repo, dolet_id=dolet_id, approved_by=cb.from_user.id)
    except ShiftError as e:
        await cb.answer(str(e), show_alert=True)
        return

    await cb.message.edit_text(
        f"❌ Долёт на ${dolet.amount:,.2f} отклонён "
        f"(@{cb.from_user.username or cb.from_user.id})."
    )
    await cb.answer("Отклонено.")

class ManualDoletFSM(StatesGroup):
    waiting_data = State()


@router.message(ManualDoletFSM.waiting_data, F.text)
async def manual_dolet_data(
    msg: Message,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    """
    Тимлид вводит: дата время от кому сумма
    Например: 30.11.2026 19:46 @petr @ivan 24.00
    """
    if not (groups_repo.is_superadmin(msg.from_user.id)
            or groups_repo.groups_for_admin(msg.from_user.id)):
        await msg.answer("Нет прав.")
        await state.clear()
        return

    parts = msg.text.strip().split()
    if len(parts) != 5:
        await msg.answer(
            "❌ Нужно 5 значений: <code>дата время от кому сумма</code>\n"
            "Пример: <code>30.11.2026 19:46 @petr @ivan 24.00</code>",
            reply_markup=None,
        )
        return

    date_str, time_str, from_str, to_str, amount_str = parts

    # Парсим дату+время
    try:
        dolet_date = datetime.strptime(f"{date_str} {time_str}", "%d.%m.%Y %H:%M")
    except ValueError:
        await msg.answer(
            "❌ Неверный формат даты/времени. Пример: <code>30.11.2026 19:46</code>"
        )
        return

    # Парсим сумму
    try:
        amount = Decimal(amount_str.replace(",", "."))
    except InvalidOperation:
        await msg.answer("❌ Неверная сумма. Пример: <code>24.00</code>")
        return

    # Ищем пользователей по @username
    from_user = groups_repo.get_user_by_username(from_str.lstrip("@"))
    if from_user is None:
        await msg.answer(f"❌ Пользователь {from_str} не найден.\nПопросите пользователя написать боту.")
        return

    to_user = groups_repo.get_user_by_username(to_str.lstrip("@"))
    if to_user is None:
        await msg.answer(f"❌ Пользователь {to_str} не найден.\nПопросите пользователя написать боту.")
        return

    st = await state.get_data()
    await state.clear()

    group_id = st["group_id"]
    account_id = st["account_id"]
    acc_name = st["acc_name"]
    screenshot_id = st.get("screenshot_id")

    # Ищем смену по времени
    found = find_shift_by_time(
        repo,
        group_id=group_id,
        account_id=account_id,
        moment=dolet_date,
    )

    if found is None:
        await msg.answer(
            f"⚠️ Смена на аккаунте {acc_name} в {dolet_date:%d.%m.%Y %H:%M} "
            f"не найдена. Долёт не создан."
        )
        return

    # Создаём долёт
    dolet = create_dolet(
        repo, groups_repo,
        group_id=group_id,
        account_id=account_id,
        from_user_id=from_user.user_id,
        to_user_id=to_user.user_id,
        from_shift_id=found.id,
        amount=amount,
        dolet_date=dolet_date,
        screenshot_id=screenshot_id,
    )

    await msg.answer(
        f"✅ Долёт #{dolet.id} создан:\n"
        f"Дата: {dolet_date:%d.%m.%Y %H:%M}\n"
        f"От: {from_str}\n"
        f"Кому: {to_str}\n"
        f"Сумма: ${amount:,.2f}"
    )

    # Уведомляем тимлидов (кнопки апрува)
    group = groups_repo.get_by_id(group_id)
    await _send_approval(
        msg.bot, groups_repo, dolet, group,
        to_user.user_id, from_user.user_id, acc_name, dolet_date,
    )