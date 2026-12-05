from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Entry, Prize, Raffle, Referral, User, utcnow
from app.quality import score_referral

SPIN_MS = 5600
OWNER_ID = 8585141542


def color_for(uid: int) -> str:
    mixed = (uid * 2654435761) & 0xFFFFFFFF
    hue = (mixed % 3600) / 10
    return f"hsl({hue:.1f} 78% 56%)"


def aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def upsert_user(db: Session, tg: dict) -> User:
    uid = int(tg["id"])
    user = db.get(User, uid)
    if user is None:
        user = User(id=uid)
        db.add(user)
    user.username = tg.get("username")
    user.first_name = tg.get("first_name") or ""
    user.last_name = tg.get("last_name") or ""
    user.photo_url = tg.get("photo_url")
    user.is_premium = bool(tg.get("is_premium"))
    user.language_code = tg.get("language_code")
    db.commit()
    db.refresh(user)
    return user


def display_name(user: User) -> str:
    name = f"{user.first_name} {user.last_name}".strip()
    return name or (user.username or f"id{user.id}")


def parse_start(start: str | None) -> tuple[int, int] | None:
    if not start or not start.startswith("c"):
        return None
    body = start[1:]
    if "_" not in body:
        return None
    a, b = body.split("_", 1)
    if a.isdigit() and b.isdigit():
        return int(a), int(b)
    return None


def new_seed() -> tuple[str, str]:
    seed = secrets.token_hex(16)
    return seed, hashlib.sha256(seed.encode()).hexdigest()


def settle_spin(db: Session, raffle: Raffle) -> Raffle:
    if raffle.status != "spinning" or raffle.spin_at is None:
        return raffle
    started = aware(raffle.spin_at)
    if started and datetime.now(timezone.utc) - started >= timedelta(milliseconds=SPIN_MS + 400):
        raffle.status = "done"
        db.commit()
        db.refresh(raffle)
    return raffle


def entry_of(db: Session, raffle_id: int, user_id: int) -> Entry | None:
    return db.scalar(select(Entry).where(Entry.raffle_id == raffle_id, Entry.user_id == user_id))


def counted_refs(db: Session, raffle_id: int, user_id: int) -> list[Referral]:
    return list(
        db.scalars(
            select(Referral).where(
                Referral.raffle_id == raffle_id,
                Referral.referrer_id == user_id,
                Referral.status == "counted",
            )
        )
    )


def weight_of(db: Session, entry: Entry) -> float:
    user = db.get(User, entry.user_id)
    if user is not None and user.banned:
        return 0.0
    if not entry.subscribed:
        return 0.0
    refs = counted_refs(db, entry.raffle_id, entry.user_id)
    raw = 1.0 + sum(max(0.0, r.quality) for r in refs) + max(0, entry.bonus_refs or 0)
    return max(0.0, raw * max(0.0, entry.odds_mult))


def board(db: Session, raffle: Raffle, me_id: int | None) -> list[dict]:
    entries = list(db.scalars(select(Entry).where(Entry.raffle_id == raffle.id)))
    rows = []
    for e in entries:
        user = db.get(User, e.user_id)
        if user is None:
            continue
        w = weight_of(db, e)
        refs = counted_refs(db, raffle.id, e.user_id)
        rows.append(
            {
                "id": str(user.id),
                "name": display_name(user),
                "photo": user.photo_url,
                "weight": round(w, 3),
                "subscribed": e.subscribed,
                "odds_mult": e.odds_mult,
                "refs": len(refs) + max(0, e.bonus_refs or 0),
                "bonus_refs": max(0, e.bonus_refs or 0),
                "banned": bool(user.banned),
                "me": me_id == user.id,
                "color": color_for(user.id),
            }
        )
    total = sum(r["weight"] for r in rows) or 0
    for r in rows:
        r["share"] = (r["weight"] / total) if total else 0
    rows.sort(key=lambda r: r["weight"], reverse=True)
    return rows


def bind_referral(db: Session, raffle: Raffle, referee: User, start: str | None) -> None:
    parsed = parse_start(start)
    if not parsed:
        return
    raffle_id, referrer_id = parsed
    if raffle_id != raffle.id or referrer_id == referee.id:
        return
    if db.get(User, referrer_id) is None:
        return
    exists = db.scalar(
        select(Referral).where(Referral.raffle_id == raffle.id, Referral.referee_id == referee.id)
    )
    if exists:
        return
    db.add(
        Referral(
            raffle_id=raffle.id,
            referrer_id=referrer_id,
            referee_id=referee.id,
            status="pending",
        )
    )
    db.commit()


def burst_count(db: Session, raffle_id: int, referrer_id: int) -> int:
    since = datetime.now(timezone.utc) - timedelta(minutes=12)
    rows = list(
        db.scalars(
            select(Referral).where(
                Referral.raffle_id == raffle_id,
                Referral.referrer_id == referrer_id,
            )
        )
    )
    n = 0
    for r in rows:
        created = aware(r.created_at)
        if created and created >= since:
            n += 1
    return n


def qualify_referral(db: Session, raffle: Raffle, referee: User) -> None:
    ref = db.scalar(
        select(Referral).where(Referral.raffle_id == raffle.id, Referral.referee_id == referee.id)
    )
    if ref is None or ref.status == "rejected":
        return
    entry = entry_of(db, raffle.id, referee.id)
    if entry is None or not entry.subscribed:
        return
    joined_after = None
    created = aware(ref.created_at)
    joined = aware(entry.joined_at)
    if created and joined:
        joined_after = max(0.0, (joined - created).total_seconds())
    quality, flags = score_referral(
        referee,
        burst=burst_count(db, raffle.id, ref.referrer_id),
        joined_after_sec=joined_after,
        referrer_id=ref.referrer_id,
    )
    ref.quality = quality
    ref.flags = ",".join(flags)
    ref.status = "counted"
    ref.counted_at = utcnow()
    db.commit()


def pick_winner(raffle: Raffle, rows: list[dict]) -> int | None:
    live = [r for r in rows if r["weight"] > 0]
    if not live:
        return None
    digest = hmac.new(raffle.seed.encode(), str(raffle.id).encode(), hashlib.sha256).digest()
    rnd = int.from_bytes(digest[:8], "big") / 2**64
    total = sum(r["weight"] for r in live)
    t = rnd * total
    for r in live:
        t -= r["weight"]
        if t <= 0:
            return int(r["id"])
    return int(live[-1]["id"])


def award(db: Session, raffle: Raffle, winner_id: int) -> None:
    if db.scalar(select(Prize).where(Prize.raffle_id == raffle.id)):
        return
    db.add(
        Prize(
            user_id=winner_id,
            raffle_id=raffle.id,
            nft_name=raffle.nft_name,
            nft_image=raffle.nft_image,
            nft_collection=raffle.nft_collection,
            nft_number=raffle.nft_number,
        )
    )
    db.commit()


def raffle_out(db: Session, raffle: Raffle, me: User | None, *, admin: bool = False) -> dict:
    settle_spin(db, raffle)
    me_id = me.id if me else None
    rows = board(db, raffle, me_id)
    mine = next((r for r in rows if r["me"]), None)
    entry = entry_of(db, raffle.id, me_id) if me_id else None
    refs = []
    if me_id:
        refs = list(
            db.scalars(
                select(Referral).where(Referral.raffle_id == raffle.id, Referral.referrer_id == me_id)
            )
        )
    winner = None
    if raffle.winner_id:
        wu = db.get(User, raffle.winner_id)
        if wu:
            winner = {"id": str(wu.id), "name": display_name(wu), "photo": wu.photo_url}
    bot_user = settings.bot_username
    invite = ""
    if me_id:
        invite = f"c{raffle.id}_{me_id}"
    out = {
        "id": raffle.id,
        "title": raffle.title,
        "status": raffle.status,
        "ends_at": aware(raffle.ends_at).isoformat() if raffle.ends_at else None,
        "closed": raffle_closed(raffle),
        "channels": channels_of(raffle),
        "nft": {
            "name": raffle.nft_name,
            "image": raffle.nft_image,
            "collection": raffle.nft_collection,
            "number": raffle.nft_number,
        },
        "seed_hash": raffle.seed_hash,
        "seed": raffle.seed if raffle.status in ("spinning", "done") else None,
        "winner": winner,
        "spin_at": aware(raffle.spin_at).isoformat() if raffle.spin_at else None,
        "spin_ms": SPIN_MS,
        "players": rows,
        "total_weight": round(sum(r["weight"] for r in rows), 3),
        "me": {
            "joined": entry is not None,
            "subscribed": bool(entry and entry.subscribed),
            "weight": mine["weight"] if mine else 0,
            "share": mine["share"] if mine else 0,
            "odds_mult": entry.odds_mult if entry else 1,
            "refs_counted": sum(1 for r in refs if r.status == "counted") + max(0, (entry.bonus_refs if entry else 0) or 0),
            "refs_pending": sum(1 for r in refs if r.status == "pending"),
            "refs_rejected": sum(1 for r in refs if r.status == "rejected"),
            "invite": invite,
        },
        "bot_username": bot_user,
    }
    if admin:
        out["admin"] = True
        out["nft_url"] = raffle.nft_url
    return out


def raffle_closed(raffle: Raffle) -> bool:
    if raffle.status != "live":
        return raffle.status in ("spinning", "done")
    end = aware(raffle.ends_at)
    return bool(end and datetime.now(timezone.utc) >= end)


def channels_of(raffle: Raffle) -> list[dict]:
    import json

    rows: list[dict] = []
    try:
        raw = json.loads(raffle.channels_json or "[]")
        if isinstance(raw, list):
            rows = [r for r in raw if isinstance(r, dict) and (r.get("chat") or r.get("url"))]
    except json.JSONDecodeError:
        rows = []
    if not rows and (raffle.channel or raffle.channel_url):
        rows = [{"chat": raffle.channel, "url": raffle.channel_url, "title": raffle.channel or "Канал"}]
    out = []
    for r in rows:
        chat = str(r.get("chat") or "").strip()
        url = str(r.get("url") or "").strip()
        if not chat and "t.me/" in url:
            slug = url.rstrip("/").split("t.me/")[-1].split("/")[0].split("?")[0]
            if slug and slug not in ("+", "joinchat") and not slug.startswith("+"):
                chat = "@" + slug
        title = str(r.get("title") or chat or "Канал").strip()
        if not url and chat.startswith("@"):
            url = f"https://t.me/{chat[1:]}"
        elif not url and chat and not chat.lstrip("-").isdigit():
            url = f"https://t.me/{chat.lstrip('@')}"
        out.append({"chat": chat, "url": url, "title": title})
    return out


def traffic(db: Session, raffle: Raffle) -> list[dict]:
    entries = list(db.scalars(select(Entry).where(Entry.raffle_id == raffle.id)))
    out = []
    for e in entries:
        user = db.get(User, e.user_id)
        if user is None:
            continue
        refs = list(
            db.scalars(
                select(Referral).where(Referral.raffle_id == raffle.id, Referral.referrer_id == e.user_id)
            )
        )
        counted = [r for r in refs if r.status == "counted"]
        avg_q = (sum(r.quality for r in counted) / len(counted)) if counted else 1.0
        low = sum(1 for r in counted if r.quality < 0.4)
        out.append(
            {
                "user_id": user.id,
                "name": display_name(user),
                "username": user.username,
                "photo": user.photo_url,
                "banned": bool(user.banned),
                "subscribed": e.subscribed,
                "odds_mult": e.odds_mult,
                "weight": round(weight_of(db, e), 3),
                "share": 0.0,
                "refs": len(refs) + max(0, e.bonus_refs or 0),
                "counted": len(counted) + max(0, e.bonus_refs or 0),
                "bonus_refs": max(0, e.bonus_refs or 0),
                "pending": sum(1 for r in refs if r.status == "pending"),
                "rejected": sum(1 for r in refs if r.status == "rejected"),
                "avg_quality": round(avg_q, 3),
                "low_quality": low,
                "referrals": [
                    {
                        "id": r.id,
                        "referee_id": r.referee_id,
                        "name": display_name(db.get(User, r.referee_id)) if db.get(User, r.referee_id) else str(r.referee_id),
                        "status": r.status,
                        "quality": r.quality,
                        "flags": [f for f in r.flags.split(",") if f],
                    }
                    for r in refs
                ],
            }
        )
    total = sum(r["weight"] for r in out) or 0
    for r in out:
        r["share"] = (r["weight"] / total) if total else 0
    out.sort(key=lambda r: r["share"], reverse=True)
    return out


def participants_count(db: Session, raffle_id: int) -> int:
    return int(db.scalar(select(func.count()).select_from(Entry).where(Entry.raffle_id == raffle_id)) or 0)
