from __future__ import annotations

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message

from aiogram.fsm.context import FSMContext

from app.repository_groups import GroupsRepository

router = Router(name="help")

@router.message(Command("help"))
async def cmd_help(msg: Message, groups_repo: GroupsRepository) -> None:
    user_id = msg.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    if msg.chat.type in ("group", "supergroup"):
        # В группе — только для сотрудников
        await msg.answer(
            "📖 <b>Команды:</b>\n"
            "/enter &lt;аккаунт&gt; + фото — открыть смену\n"
            "/exit &lt;аккаунт&gt; + фото — закрыть смену\n"
            "/dolet @username + фото — перевести долёт\n"
        )
        return

    # В ЛС — по роли
    lines = []

    if is_sa:
        lines += [
            "📖 <b>Справка</b>\n",
            "<b>Супер-админ:</b>",
            "/admin — панель управления",
            "/groups — список групп",
            "/rename_group &lt;старое&gt; &lt;новое&gt;",
            "/set_percent &lt;группа&gt; &lt;процент&gt;",
            "/add_teamlead &lt;группа&gt; &lt;@username&gt;",
            "/remove_teamlead &lt;группа&gt; &lt;@username&gt;",
            "/add_superadmin &lt;@username&gt;",
            "/remove_superadmin &lt;@username&gt;",
            "/export — выгрузить CSV",
            "/cancel — выйти из режима",
            "",
        ]

    elif my_groups:
        lines += [
            "📖 <b>Справка</b>\n",
            "<b>Тимлид:</b>",
            "/pending — висящие долёты",
            "/fix — исправить смену по ID",
            "/export — выгрузить CSV по группе",
            "/cancel — выйти из режима",
            "",
        ]

    else:
        lines += [
            "📖 <b>Справка</b>\n",
            "<b>Сотрудник:</b>",
            "/enter &lt;аккаунт&gt; + фото — открыть смену",
            "/exit &lt;аккаунт&gt; + фото — закрыть смену",
            "/dolet @username + фото — перевести долёт",
            "/day — итог за сегодня",
            "/month — итог за месяц (с первого числа)",
            "/period — итог за период (с 1 по 15 или с 16 по конец месяца)",
            "/custom &lt;начало&gt; &lt;конец&gt; — итог за выбранный промежуток",
            "/export — выгрузить отчет",
            "",
        ]

    await msg.answer("\n".join(lines))

@router.message(Command("cancel"))
async def cmd_cancel(msg: Message, state: FSMContext) -> None:
    current = await state.get_state()
    if current is None:
        await msg.answer("Вы не в каком-либо режиме.")
        return
    await state.clear()
    await msg.answer("✅ Режим отменён.")