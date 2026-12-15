"""
Хендлеры долётов: /dolet @username + фото.

Логика:
    1. Сотрудник пишет /dolet @ivan и присылает фото.
    2. Бот распознаёт сумму через OCR.
    3. Создаёт Dolet(status=PENDING).
    4. В группу уходит сообщение тимлиду с кнопками [✅][❌].
    5. Тимлид жмёт ✅ или ❌.
"""
from __future__ import annotations

import asyncio
import re
import tempfile
from decimal import Decimal
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
)

from app.models import Group
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.services.ocr_dolet import extract_dolet_amount
from app.services.dolets import create_dolet, approve_dolet, reject_dolet
from app.repository import ShiftError

router = Router(name="dolet")


# Регулярка: "/dolet @ivan" или "/dolet ivan"
DOLET_RE = re.compile(r"^/dolet\s+(?P<to>@?\S+)", re.IGNORECASE)


class ManualDolet(StatesGroup):
    waiting_amount = State()


@router.message(F.photo, F.caption.regexp(DOLET_RE))
async def on_dolet_photo(
    msg: Message,
    bot: Bot,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    group: Group,
) -> None:
    m = DOLET_RE.match(msg.caption)
    to_username = m["to"]

    # Аккаунт — берём из первой открытой смены сотрудника в этой группе
    # (долёт привязан к аккаунту, на котором работает сотрудник)
    all_my_shifts = repo.shifts_for_employee(msg.from_user.id, group.id)
    open_shifts = [s for s in all_my_shifts if s.status == "open"]
    if not open_shifts:
        await msg.reply("❌ У вас нет открытой смены. Долёт можно отправить только во время смены.")
        return
    account_id = open_shifts[0].account_id

    # Скачиваем и распознаём
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        await bot.download(msg.photo[-1], destination=tmp_path)
        amount = await asyncio.to_thread(extract_dolet_amount, tmp_path)

        if amount is None:
            # OCR не справился → FSM
            await state.update_data(
                to_username=to_username,
                account_id=account_id,
                group_id=group.id,
                from_user_id=msg.from_user.id,
                screenshot_id=msg.photo[-1].file_id,
            )
            await state.set_state(ManualDolet.waiting_amount)
            await msg.reply(
                "❌ Не удалось распознать сумму долёта.\n"
                "Введите сумму вручную:\n"
                "Например: <code>15.00</code>"
            )
            return

        # Создаём долёт
        try:
            dolet = create_dolet(
                repo, groups_repo,
                group_id=group.id,
                account_id=account_id,
                from_user_id=msg.from_user.id,
                to_username=to_username,
                amount=amount,
                screenshot_id=msg.photo[-1].file_id,
            )
        except ShiftError as e:
            await msg.reply(f"❌ {e}")
            return

        # Отправляем тимлидам кнопки
        await _send_approval(bot, groups_repo, dolet, group, to_username, msg.from_user)

    finally:
        tmp_path.unlink(missing_ok=True)


@router.message(ManualDolet.waiting_amount, F.text)
async def manual_dolet_amount(
    msg: Message,
    bot: Bot,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    try:
        amount = Decimal(msg.text.strip().replace(",", "."))
    except Exception:
        await msg.reply("Не удалось распарсить число. Пример: <code>15.00</code>")
        return

    st = await state.get_data()
    await state.clear()

    group = groups_repo.get_by_id(st["group_id"])

    try:
        dolet = create_dolet(
            repo, groups_repo,
            group_id=st["group_id"],
            account_id=st["account_id"],
            from_user_id=st["from_user_id"],
            to_username=st["to_username"],
            amount=amount,
            screenshot_id=st.get("screenshot_id"),
        )
    except ShiftError as e:
        await msg.reply(f"❌ {e}")
        return

    await _send_approval(bot, groups_repo, dolet, group, st["to_username"], msg.from_user)


async def _send_approval(
    bot: Bot,
    groups_repo: GroupsRepository,
    dolet,
    group: Group,
    to_username: str,
    from_user,
) -> None:
    """Отправить кнопки апрува тимлидам группы."""
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Апрувить", callback_data=f"approve_dolet:{dolet.id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject_dolet:{dolet.id}"),
    ]])

    text = (
        f"💸 <b>Запрос на долёт</b>\n\n"
        f"От: @{from_user.username or from_user.id}\n"
        f"Кому: {to_username}\n"
        f"Сумма: <b>${dolet.amount:,.2f}</b>\n\n"
        f"Подтвердить?"
    )

    # Отправляем всем тимлидам группы
    admins = groups_repo.list_group_admins(group.id)
    if not admins:
        await bot.send_message(
            group.chat_id,
            "⚠️ Нет тимлидов в группе. Долёт не может быть подтверждён."
        )
        return

    for a in admins:
        try:
            await bot.send_message(a.user_id, text, reply_markup=kb)
        except Exception:
            continue

    # Дополнительно отправим в группу (без кнопок) для прозрачности
    try:
        await bot.send_message(group.chat_id, text)
    except Exception:
        pass


# ---------------------------------------------------------------- approve/reject

@router.callback_query(F.data.startswith("approve_dolet:"))
async def cb_approve_dolet(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository
) -> None:
    dolet_id = int(cb.data.split(":", 1)[1])
    dolet = repo.get_dolet(dolet_id)
    if dolet is None:
        await cb.answer("Долёт не найден.", show_alert=True)
        return

    # Проверка прав: только тимлид этой группы или супер-админ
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
    cb: CallbackQuery, repo: SQLiteRepository, groups_repo: GroupsRepository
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