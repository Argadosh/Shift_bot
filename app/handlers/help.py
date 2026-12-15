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
    lines = ["📖 <b>Справка</b>\n"]

    if is_sa:
        lines += [
            "<b>Супер-админ:</b>",
            "/admin — панель управления",
            "/groups — список групп",
            "/set_percent &lt;chat_id&gt; &lt;percent&gt;",
            "/add_timlid — назначить тимлида (@username)",
            "/add_superadmin — назначить супер-админа (@username)",
            "/remove_superadmin &lt;user_id&gt;",
            "/cancel — для выхода из режима работы",
            "/export — выгрузить CSV",
            "",
        ]

    if my_groups:
        lines += [
            "<b>Тимлид:</b>",
            "/pending — висящие долёты",
            "/fix — исправить смену по ID",
            "/export — выгрузить CSV по группе",
            "/cancel — выйти из режима",
            "",
        ]

    lines += [
        "<b>Сотрудник:</b>",
        "/enter &lt;аккаунт&gt; + фото — открыть смену",
        "/exit &lt;аккаунт&gt; + фото — закрыть смену",
        "/dolet @username + фото — перевести долёт",
        "/day — итог за сегодня",
        "/week — итог за неделю (с понедельника)",
        "/month — итог за месяц (с первого числа)",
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