"""Demo wheel so the browser preview is never an empty ring."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Entry, Raffle, Referral, User
from app.service import new_seed

DEMO_PLAYERS = [
    (910001, "Мира", "mira_ld", True, 1.0),
    (910002, "Саша", "sasha_roll", False, 1.0),
    (910003, "Кира", "kira_n", True, 1.15),
    (910004, "Лев", None, False, 1.0),
    (910005, "Нора", "nora", True, 0.85),
    (910006, "Тимур", "timur_g", False, 1.0),
    (910007, "Алина", "alina", True, 1.0),
    (910008, "Марк", None, False, 0.4),
    (910009, "Ева", "eva_p", True, 1.3),
    (910010, "Олег", "oleg", False, 1.0),
]


def seed_if_empty(db: Session) -> None:
    from app.config import settings

    if not settings.debug:
        return
    live = db.scalar(select(Raffle.id).where(Raffle.status.in_(("live", "spinning", "draft"))).limit(1))
    if live:
        return
    if db.scalar(select(Raffle.id).limit(1)):
        _open_demo(db)
        return
    _open_demo(db, with_players=True)


def _open_demo(db: Session, with_players: bool = False) -> None:
    seed, seed_hash = new_seed()
    raffle = Raffle(
        title="Bonded Ring",
        channel="",
        channel_url="https://t.me/telegram",
        nft_name="Bonded Ring",
        nft_image="/nft/bondedring.webp",
        nft_collection="Bonded Ring",
        nft_number=1,
        status="live",
        seed=seed,
        seed_hash=seed_hash,
        created_by=1,
    )
    db.add(raffle)
    db.flush()

    def ensure_user(uid: int, name: str, username: str | None, premium: bool = False, photo: str | None = None, lang: str | None = "ru"):
        if db.get(User, uid) is None:
            db.add(
                User(
                    id=uid,
                    first_name=name,
                    username=username,
                    is_premium=premium,
                    language_code=lang,
                    photo_url=photo,
                )
            )

    for uid, name, username, premium, mult in DEMO_PLAYERS:
        ensure_user(uid, name, username, premium)
        db.add(Entry(raffle_id=raffle.id, user_id=uid, subscribed=True, odds_mult=mult))
    db.flush()

    clean = [
        (920001, "Даша", "dasha"),
        (920002, "Илья", "ilya_k"),
        (920003, "Соня", "sonya"),
        (920004, "Паша", "pasha"),
    ]
    farm = [
        (930001, "user", None),
        (930002, "user", None),
        (930003, "aaa", None),
        (930004, "bot", None),
        (930005, "x", None),
        (930006, "q", None),
        (930007, "n", None),
    ]
    for uid, name, username in clean:
        ensure_user(uid, name, username, photo="demo")
        db.add(Entry(raffle_id=raffle.id, user_id=uid, subscribed=True, odds_mult=1))
        db.add(
            Referral(
                raffle_id=raffle.id,
                referrer_id=910001,
                referee_id=uid,
                status="counted",
                quality=1.05,
                flags="clean",
            )
        )
    for uid, name, username in farm:
        ensure_user(uid, name, username, lang=None)
        db.add(Entry(raffle_id=raffle.id, user_id=uid, subscribed=True, odds_mult=1))
        db.add(
            Referral(
                raffle_id=raffle.id,
                referrer_id=910008,
                referee_id=uid,
                status="counted",
                quality=0.18,
                flags="no_username,no_photo,burst_6,low",
            )
        )
    db.commit()
