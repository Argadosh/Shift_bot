from __future__ import annotations

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message

from app.repository_groups import GroupsRepository

router = Router(name="help")

@router.message(Command("help"))
async def cmd_help(msg: Message, groups_repo: GroupsRepository) -> None:
    user_id = msg.from_user.id
    is_sa = groups_repo.is_superadmin(user_id)
    my_groups = groups_repo.groups_for_admin(user_id)

    lines = ["📖 <b>Справка</b>\n"]

    if msg.chat.type in ("group", "supergroup"):
        lines += [
            "<b>Для сотрудников:</b>",
            "/enter &lt;аккаунт&gt; + фото — открыть смену",
            "/exit &lt;аккаунт&gt; + фото — закрыть смену",
            "/dolet @username + фото — перевести долёт",
            "/day — итог за сегодня",
            "/week — итог за неделю (с понедельника)",
            "/month — итог за месяц (с первого числа)",
            "/export — выгрузить отчет",
            "",
        ]

    if my_groups or is_sa:
        lines += [
            "<b>Для тимлидов:</b>",
            "/pending — висящие долёты",
            "/fix — исправить смену по ID",
            "/export — выгрузить CSV по группе",
            "",
        ]

    if is_sa:
        lines += [
            "<b>Для супер-админов:</b>",
            "/admin — панель управления",
            "/groups — список групп",
            "/set_percent &lt;chat_id&gt; &lt;percent&gt; — процент",
            "/add_timlid — назначить тимлида",
            "/add_superadmin — назначить супер-админа",
            "",
        ]

    await msg.answer("\n".join(lines))