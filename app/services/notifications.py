from __future__ import annotations

from aiogram import Bot

from app.repository_groups import GroupsRepository
from app.models import Group


async def notify_group_changes(
    bot: Bot,
    groups_repo: GroupsRepository,
    group: Group,
    text: str,
    initiator_id: int,
) -> None:
    initiator = groups_repo.get_user(initiator_id)
    initiator_name = (
        f"@{initiator.username}" if initiator and initiator.username
        else str(initiator_id)
    )

    full_text = (
        f"📢 <b>Изменение в группе «{group.name or group.chat_id}»</b>\n\n"
        f"{text}\n\n"
        f"Инициатор: {initiator_name}"
    )

    # Все супер-админы
    recipients: set[int] = set()
    for sa in groups_repo.list_superadmins():
        recipients.add(sa.user_id)
    # Тимлиды этой группы
    for a in groups_repo.list_group_admins(group.id):
        recipients.add(a.user_id)

    for uid in recipients:
        try:
            await bot.send_message(uid, full_text)
        except Exception:
            continue