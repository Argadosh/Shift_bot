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
    is_tl = groups_repo.groups_for_admin(user_id)

    if msg.chat.type in ("group", "supergroup"):
        await msg.answer(
            "📖 <b>Команды:</b>\n"
            "/enter &lt;аккаунт&gt; + фото — открыть смену\n"
            "/exit &lt;аккаунт&gt; + фото — закрыть смену\n"
            "/dolet @username + фото — перевести долёт\n"
        )
        return

    if not (is_sa or is_tl):
        lines = [
            "📖 <b>Справка</b>\n",
            "/day — итог за сегодня",
            "/month — итог за месяц (с первого числа)",
            "/period — итог за период (с 1 по 15 или с 16 по конец месяца)",
            "/custom &lt;ДД.ММ.ГГГГ&gt; &lt;ДД.ММ.ГГГГ&gt; — итог за выбранный промежуток",
            "",
        ]
        await msg.answer("\n".join(lines))

    return

