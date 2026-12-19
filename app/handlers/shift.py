"""
Хендлеры смен: /enter и /exit.

Логика:
    1. Сотрудник присылает фото с подписью "/enter адидас" или "/exit адидас".
    2. Бот скачивает фото, отправляет в OCR (под Lock).
    3. Если OCR не справился — FSM: ждём НЕТТО, подписки, рефералы, стримы вручную.
    4. Вызываем open_shift / close_shift.
    5. На /exit — отправляем отчёт в группу.
"""
from __future__ import annotations

import re
import tempfile
from decimal import Decimal
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from app.models import Group
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.services.ocr_queue import ocr_extract
from app.services.shifts import open_shift, close_shift
from app.services.reports import render_shift_report
from app.repository import ShiftError
from app.config import now_msk

router = Router(name="shift")


CMD_RE = re.compile(
    r"^/(?P<kind>enter|exit)\s+(?P<account>\S+)",
    re.IGNORECASE,
)


class ManualEntry(StatesGroup):
    waiting_start_data = State()
    waiting_end_data = State()


@router.message(F.photo, F.caption.regexp(CMD_RE))
async def on_shift_photo(
    msg: Message,
    bot: Bot,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
    group: Group,
) -> None:
    print(f"DEBUG: caption={msg.caption!r}, photo={bool(msg.photo)}")
    m = CMD_RE.match(msg.caption)
    kind = m["kind"].lower()
    account_name = m["account"].strip().lower()

    account = groups_repo.get_or_create_account(group.id, account_name)

    # Скачиваем фото
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        await bot.download(msg.photo[-1], destination=tmp_path)
        stats = await ocr_extract(tmp_path)

        if stats is None or stats.get("warnings"):
            if stats and stats.get("raw"):
                raw = stats["raw"]
                lines = ["🔍 <b>Что нашёл OCR:</b>"]
                for i, val in enumerate(raw):
                    lines.append(f"{i+1}. {val}")
                await msg.reply("\n".join(lines))
            # OCR не справился ИЛИ есть предупреждения → FSM
            await state.update_data(
                account_id=account.id,
                kind=kind,
                group_id=group.id,
                employee_id=msg.from_user.id,
            )
            if kind == "enter":
                await state.set_state(ManualEntry.waiting_start_data)
                await msg.reply(
                    "❌ Не удалось распознать скрин (или сумма не сошлась).\n"
                    "Введите данные вручную в формате:\n"
                    "<code>Команда Аккаунт НЕТТО подписки рефералы стримы</code>\n"
                    "Например: <code>/enter model 100.00 1.00 0.00 0.00</code>"
                )
            else:
                await state.set_state(ManualEntry.waiting_end_data)
                await msg.reply(
                    "❌ Не удалось распознать скрин (или сумма не сошлась).\n"
                    "Введите данные вручную в формате:\n"
                    "<code>Команда Аккаунт НЕТТО подписки рефералы стримы</code>\n"
                    "Например: <code>/exit model 100.00 1.00 0.00 0.00</code>"
                )
            return

        # OCR сработал
        if kind == "enter":
            try:
                shift, auto_closed = open_shift(
                    repo,
                    group_id=group.id,
                    account_id=account.id,
                    employee_id=msg.from_user.id,
                    start_net=stats["total_net"],
                    start_subs_net=stats["subscriptions_net"],
                    start_refs_net=stats.get("referrals_net", Decimal("0")),
                    start_streams_net=stats.get("streams_net", Decimal("0")),
                    percent=group.percent,
                    screenshot_id=msg.photo[-1].file_id,
                )
            except ShiftError as e:
                await msg.reply(f"❌ {e}")
                return

            text = (
                f"✅ Смена #{shift.id} на «{account.name}» открыта.\n"
                f"НЕТТО: ${stats['total_net']:,.2f}\n"
            )
            if auto_closed:
                text += (
                    f"\n\n⚠️ Автоматически закрыта смена "
                    f"#{auto_closed.id} (сотрудник {auto_closed.employee_id})."
                )
            await msg.reply(text)

        else:  # exit
            try:
                shift = close_shift(
                    repo,
                    group_id=group.id,
                    account_id=account.id,
                    employee_id=msg.from_user.id,
                    end_net=stats["total_net"],
                    end_subs_net=stats["subscriptions_net"],
                    end_refs_net=stats.get("referrals_net", Decimal("0")),
                    end_streams_net=stats.get("streams_net", Decimal("0")),
                    screenshot_id=msg.photo[-1].file_id,
                )
            except ShiftError as e:
                await msg.reply(f"❌ {e}")
                return

            report = render_shift_report(
                shift,
                account.name if account else "?",
                groups_repo,
                repo,
                group.percent,
            )
            await msg.reply(report)

    finally:
        tmp_path.unlink(missing_ok=True)


# ---------------------------------------------------------------- ручной ввод

async def _parse_manual_data(text: str) -> tuple[Decimal, Decimal, Decimal, Decimal] | None:
    parts = text.strip().split()
    if len(parts) != 6:
        return None
    parts = parts[2:]
    try:
        return (
            Decimal(parts[0].replace(",", ".")),
            Decimal(parts[1].replace(",", ".")),
            Decimal(parts[2].replace(",", ".")),
            Decimal(parts[3].replace(",", ".")),
        )
    except Exception:
        return None


@router.message(ManualEntry.waiting_start_data, F.text)
async def manual_start_data(
    msg: Message,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    data = await _parse_manual_data(msg.text)
    if data is None:
        await msg.reply(
            "Нужно 4 числа через пробел: <code>НЕТТО подписки рефералы стримы</code>"
        )
        return

    net, subs, refs, streams = data
    st = await state.get_data()
    await state.clear()

    account = groups_repo.get_account_by_id(st["account_id"])
    group = groups_repo.get_by_id(st["group_id"])
    if group is None:
        await msg.answer("❌ Группа не найдена.")
        return
    group = groups_repo.apply_next_percent_if_due(st["group_id"], now_msk())

    try:
        shift, auto_closed = open_shift(
            repo,
            group_id=st["group_id"],
            account_id=st["account_id"],
            employee_id=st["employee_id"],
            start_net=net,
            start_subs_net=subs,
            start_refs_net=refs,
            start_streams_net=streams,
            percent=group.percent, 
        )
    except ShiftError as e:
        await msg.reply(f"❌ {e}")
        return

    text = (
        f"✅ Смена #{shift.id} на «{account.name}» открыта.\n"
        f"НЕТТО: ${net:,.2f}\n"
        f"Подписки: ${subs:,.2f}"
    )
    if auto_closed:
        text += f"\n\n⚠️ Автоматически закрыта смена #{auto_closed.id}."
    await msg.reply(text)


@router.message(ManualEntry.waiting_end_data, F.text)
async def manual_end_data(
    msg: Message,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    data = await _parse_manual_data(msg.text)
    if data is None:
        await msg.reply(
            "Нужно 4 числа через пробел: <code>НЕТТО подписки рефералы стримы</code>"
        )
        return

    net, subs, refs, streams = data
    st = await state.get_data()
    await state.clear()

    account = groups_repo.get_account_by_id(st["account_id"])
    group = groups_repo.get_by_id(st["group_id"])
    if group is None:
        await msg.answer("❌ Группа не найдена.")
        return

    try:
        shift = close_shift(
            repo,
            group_id=st["group_id"],
            account_id=st["account_id"],
            employee_id=st["employee_id"],
            end_net=net,
            end_subs_net=subs,
            end_refs_net=refs,
            end_streams_net=streams,
        )
    except ShiftError as e:
        await msg.reply(f"❌ {e}")
        return

    report = render_shift_report(
        shift,
        account.name if account else "?",
        groups_repo,
        repo,
        group.percent,
    )
    await msg.reply(report)