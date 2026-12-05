from __future__ import annotations

import httpx

from app.config import settings

_OK = {"creator", "administrator", "member"}


async def subscribed_all(user_id: int, chats: list[str]) -> bool | None:
    needed = [c.strip() for c in chats if c and c.strip()]
    if not needed:
        return None
    unknown = False
    for chat in needed:
        hit = await is_subscribed(user_id, chat)
        if hit is None:
            unknown = True
            continue
        if hit is False:
            return False
    if unknown:
        return None
    return True


async def is_subscribed(user_id: int, channel: str) -> bool | None:
    """True/False from Bot API. None when the check cannot run."""
    chat = (channel or settings.channel_id or "").strip()
    if not chat or not settings.bot_token:
        return None
    url = f"https://api.telegram.org/bot{settings.bot_token}/getChatMember"
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            r = await client.get(url, params={"chat_id": chat, "user_id": user_id})
            data = r.json()
    except Exception:
        return None
    if not data.get("ok"):
        return None
    member = data.get("result") or {}
    status = member.get("status")
    if status in _OK:
        return True
    if status == "restricted":
        return bool(member.get("is_member"))
    return False
