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
from aiogram.types import Message, CallbackQuery

from app.models import Group
from app.repository_sqlite import SQLiteRepository
from app.repository_groups import GroupsRepository
from app.services.ocr_queue import ocr_extract
from app.services.shifts import open_shift, close_shift
from app.services.reports import render_shift_report
from app.repository import ShiftError
from app.config import now_msk
from app.keyboards.menu import account_choice_kb, open_shift_kb, close_shift_kb
from app.models import ShiftStatus

router = Router(name="shift")


CMD_RE = re.compile(r"^/(?P<kind>open|close)\s*$", re.IGNORECASE)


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
    m = CMD_RE.match(msg.caption)
    kind = m["kind"].lower()  # 'open' или 'close'

    # Скачиваем фото
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        await bot.download(msg.photo[-1], destination=tmp_path)
        stats = await ocr_extract(tmp_path)

        if stats is None or stats.get("warnings"):
            if stats and stats.get("raw"):
                print(f"[OCR raw] {stats['raw']}")
            await state.update_data(
                kind=kind,
                group_id=group.id,
                employee_id=msg.from_user.id,
                screenshot_id=msg.photo[-1].file_id,
            )
            if kind == "open":
                await state.set_state(ManualEntry.waiting_start_data)
                await msg.reply(
                    "❌ Не удалось распознать скрин (или сумма не сошлась).\n"
                    "Введите данные вручную в формате:\n"
                    "<code>НЕТТО подписки рефералы стримы</code>\n"
                    "Например: <code>204.80 2.80 0 0</code>"
                )
            else:
                await state.set_state(ManualEntry.waiting_end_data)
                await msg.reply(
                    "❌ Не удалось распознать скрин (или сумма не сошлась).\n"
                    "Введите данные вручную в формате:\n"
                    "<code>НЕТТО подписки рефералы стримы</code>\n"
                    "Например: <code>343.80 3.80 0 0</code>"
                )
            return

        # OCR ок — сохраняем в state и показываем кнопки
        await state.update_data(
            kind=kind,
            group_id=group.id,
            employee_id=msg.from_user.id,
            screenshot_id=msg.photo[-1].file_id,
            net=str(stats["total_net"]),
            subs=str(stats["subscriptions_net"]),
            refs=str(stats.get("referrals_net", Decimal("0"))),
            streams=str(stats.get("streams_net", Decimal("0"))),
        )

        await msg.reply(
            f"Выберите аккаунт для {'открытия' if kind == 'open' else 'закрытия'} смены:",
            reply_markup=account_choice_kb(kind),
        )

    finally:
        tmp_path.unlink(missing_ok=True)


@router.callback_query(F.data.startswith("shift_acc:"))
async def cb_shift_acc(
    cb: CallbackQuery,
    bot: Bot,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    print(f"[cb_shift_acc] data={cb.data!r}")
    parts = cb.data.split(":")
    kind = parts[1]
    acc_name = parts[2]

    st = await state.get_data()
    print(f"[cb_shift_acc] state={st}")
    await state.clear()

    group_id = st["group_id"]
    employee_id = st["employee_id"]
    screenshot_id = st.get("screenshot_id")
    net = Decimal(st["net"])
    subs = Decimal(st["subs"])
    refs = Decimal(st["refs"])
    streams = Decimal(st["streams"])

    account = groups_repo.get_account(group_id, acc_name)
    if account is None:
        await cb.answer(f"Аккаунт «{acc_name}» не найден.", show_alert=True)
        return

    # Удаляем кнопки
    try:
        await cb.message.delete()
    except Exception:
        pass

    group = groups_repo.get_by_id(group_id)

    if kind == "open":
        group = groups_repo.apply_next_percent_if_due(group_id, now_msk())
        try:
            shift, auto_closed = open_shift(
                repo,
                group_id=group_id,
                account_id=account.id,
                employee_id=employee_id,
                start_net=net,
                start_subs_net=subs,
                start_refs_net=refs,
                start_streams_net=streams,
                percent=group.percent,
                screenshot_id=screenshot_id,
            )
        except ShiftError as e:
            await cb.message.answer(f"❌ {e}")
            await cb.answer()
            return

        text = (
            f"✅ Смена на «{account.name}» открыта.\n"
            f"НЕТТО: ${net:,.2f}\n"
        )
        if auto_closed:
            text += f"\n⚠️ Автоматически закрыта смена #{auto_closed.id}."
        await cb.message.answer(text, reply_markup=open_shift_kb(shift.id))
    else:  # close
        try:
            shift = close_shift(
                repo,
                group_id=group_id,
                account_id=account.id,
                employee_id=employee_id,
                end_net=net,
                end_subs_net=subs,
                end_refs_net=refs,
                end_streams_net=streams,
                screenshot_id=screenshot_id,
            )
        except ShiftError as e:
            await cb.message.answer(f"❌ {e}")
            await cb.answer()
            return

        report = render_shift_report(
            shift,
            account.name,
            groups_repo,
            repo,
            group.percent,
        )
        await cb.message.answer(report, reply_markup=close_shift_kb(shift.id))

    await cb.answer()

# ---------------------------------------------------------------- ручной ввод

async def _parse_manual_data(text: str) -> tuple[Decimal, Decimal, Decimal, Decimal] | None:
    parts = text.strip().split()
    print(f"[_parse_manual_data] input={text!r}")
    if len(parts) != 4:
        return None
    print(f"[_parse_manual_data] result={parts}")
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
    bot: Bot,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    print(f"[manual_start_data] text={msg.text!r}")
    data = await _parse_manual_data(msg.text)
    if data is None:
        await msg.answer(
            "Нужно 4 числа через пробел: <code>НЕТТО подписки рефералы стримы</code>"
        )
        return

    net, subs, refs, streams = data
    st = await state.get_data()

    await state.update_data(
        net=str(net),
        subs=str(subs),
        refs=str(refs),
        streams=str(streams),
    )
    await state.set_state(None)   # сбрасываем FSM (ждём callback)

    await msg.answer(
        "Выберите аккаунт для открытия смены:",
        reply_markup=account_choice_kb("open"),
    )


@router.message(ManualEntry.waiting_end_data, F.text)
async def manual_end_data(
    msg: Message,
    bot: Bot,
    state: FSMContext,
    repo: SQLiteRepository,
    groups_repo: GroupsRepository,
) -> None:
    print(f"[manual_end_data] text={msg.text!r}")
    data = await _parse_manual_data(msg.text)
    if data is None:
        await msg.answer(
            "Нужно 4 числа через пробел: <code>НЕТТО подписки рефералы стримы</code>"
        )
        return

    net, subs, refs, streams = data
    st = await state.get_data()

    await state.update_data(
        net=str(net),
        subs=str(subs),
        refs=str(refs),
        streams=str(streams),
    )
    await state.set_state(None)

    await msg.answer(
        "Выберите аккаунт для закрытия смены:",
        reply_markup=account_choice_kb("close"),
    )

@router.callback_query(F.data.startswith("cancel_open:"))
async def cb_cancel_open(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    shift_id = int(cb.data.split(":")[1])
    shift = repo.get_shift(shift_id)
    if shift is None:
        await cb.answer("Смена не найдена.", show_alert=True)
        return

    # Только автор
    if shift.employee_id != cb.from_user.id:
        await cb.answer()
        return

    # Только открытую можно отменить
    if shift.status != ShiftStatus.OPEN:
        await cb.answer("Нельзя отменить: смена уже закрыта.", show_alert=True)
        return

    repo.delete_shift(shift_id)

    try:
        await cb.message.edit_text("❌ Открытие смены отменено.")
    except Exception:
        await cb.message.delete()

    await cb.answer("Отменено.")


@router.callback_query(F.data.startswith("cancel_close:"))
async def cb_cancel_close(
    cb: CallbackQuery, bot: Bot, repo: SQLiteRepository, groups_repo: GroupsRepository,
) -> None:
    shift_id = int(cb.data.split(":")[1])
    shift = repo.get_shift(shift_id)
    if shift is None:
        await cb.answer("Смена не найдена.", show_alert=True)
        return

    # Только автор
    if shift.employee_id != cb.from_user.id:
        await cb.answer()
        return

    if shift.status != ShiftStatus.CLOSED:
        await cb.answer("Смена не в статусе закрытой.", show_alert=True)
        return

    shift.end_net = None
    shift.end_subs_net = None
    shift.end_refs_net = None
    shift.end_streams_net = None
    shift.end_at = None
    shift.end_screenshot_id = None
    shift.status = ShiftStatus.OPEN

    repo.update_shift(shift)

    try:
        await cb.message.edit_text("❌ Закрытие смены отменено. Смена снова открыта.")
    except Exception:
        await cb.message.delete()

    await cb.answer("Отменено.")