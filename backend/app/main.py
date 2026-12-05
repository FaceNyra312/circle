from __future__ import annotations

import os
import time
import logging
from datetime import datetime
from pathlib import Path
from typing import Annotated

import json

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access import is_admin, is_owner
from app.auth import InitDataError, sign_init_data, validate_init_data
from app.config import settings
from app.db import Base, SessionLocal, engine, get_db, migrate
from app.models import Entry, Prize, Raffle, Staff, User, utcnow
from app.nft import resolve_nft
from app.seed import seed_if_empty
from app.service import (
    OWNER_ID,
    raffle_closed,
    award,
    bind_referral,
    board,
    channels_of,
    display_name,
    entry_of,
    new_seed,
    participants_count,
    pick_winner,
    qualify_referral,
    raffle_out,
    settle_spin,
    traffic,
    upsert_user,
)
from app.tg import subscribed_all

app = FastAPI(title="Circle", docs_url="/docs" if settings.debug else None, redoc_url=None, openapi_url="/openapi.json" if settings.debug else None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.debug else [settings.webapp_url.rstrip("/")],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

_hits: dict[str, list[float]] = {}


@app.middleware("http")
async def harden(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.url.path != "/api/health":
        ip = request.client.host if request.client else "0"
        now = time.time()
        window = [t for t in _hits.get(ip, []) if now - t < 60]
        if len(window) >= 120:
            from fastapi.responses import JSONResponse

            return JSONResponse({"detail": "Слишком много запросов"}, status_code=429)
        window.append(now)
        _hits[ip] = window
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    return response

Db = Annotated[Session, Depends(get_db)]


@app.on_event("startup")
async def startup() -> None:
    logging.basicConfig(level=logging.INFO)
    Base.metadata.create_all(engine)
    migrate()
    db = SessionLocal()
    try:
        seed_if_empty(db)
    finally:
        db.close()
    from app.bot import start_bot_task

    logging.getLogger("app.bot").info("bot task: %s", "on" if settings.bot_enabled else "off")
    start_bot_task()


def current_user(
    db: Db,
    authorization: str = Header(..., description="tma <initData>"),
) -> User:
    scheme, _, init_data = authorization.partition(" ")
    if scheme.lower() != "tma" or not init_data:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Expected tma initData")
    try:
        data = validate_init_data(init_data, settings.bot_token, settings.init_data_max_age)
    except InitDataError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid initData")
    user = upsert_user(db, data["user"])
    if user.banned and not is_admin(db, user.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Аккаунт заблокирован")
    start = data.get("start_param") or user.pending_start or None
    user._start_param = start  # type: ignore[attr-defined]
    return user


def require_admin(db: Db, user: Annotated[User, Depends(current_user)]) -> User:
    if not is_admin(db, user.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Только админ")
    return user


def require_owner(user: Annotated[User, Depends(require_admin)]) -> User:
    if not is_owner(user.id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Только владелец")
    return user


Me = Annotated[User, Depends(current_user)]
Admin = Annotated[User, Depends(require_admin)]
Owner = Annotated[User, Depends(require_owner)]


class DemoIn(BaseModel):
    face: str = "admin"
    start_param: str | None = None


class ChannelIn(BaseModel):
    chat: str = ""
    url: str = ""
    title: str = ""


class RaffleIn(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    nft_url: str = Field(min_length=8, max_length=500)
    channels: list[ChannelIn] = []
    ends_at: datetime | None = None


class OddsIn(BaseModel):
    odds_mult: float = Field(ge=0, le=10000)


class RefsIn(BaseModel):
    bonus_refs: int = Field(ge=0, le=100000)


class EndsIn(BaseModel):
    ends_at: datetime | None = None


class BanIn(BaseModel):
    banned: bool = True


class StaffIn(BaseModel):
    user_id: int


class BroadcastIn(BaseModel):
    text: str = Field(min_length=1, max_length=3500)


class PreviewIn(BaseModel):
    url: str


@app.get("/api/health")
@app.get("/health")
def health():
    return {"ok": True, "app": settings.app_name}


@app.post("/api/auth/demo")
def demo_auth(body: DemoIn):
    if not (settings.debug and settings.browser_demo):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "demo off")
    admin_id = OWNER_ID
    if body.face == "guest":
        user = {
            "id": 880011,
            "first_name": "Гость",
            "username": "circle_guest",
            "language_code": "ru",
        }
    else:
        user = {
            "id": admin_id,
            "first_name": "Админ",
            "username": "circle_admin",
            "language_code": "ru",
            "is_premium": True,
        }
    init = sign_init_data(bot_token=settings.bot_token, user=user, start_param=body.start_param)
    return {"init_data": init, "user": user, "admin": user["id"] == OWNER_ID}


@app.get("/api/me")
def me(db: Db, user: Me):
    return {
        "id": user.id,
        "name": display_name(user),
        "username": user.username,
        "photo": user.photo_url,
        "admin": is_admin(db, user.id),
        "owner": is_owner(user.id),
        "gate_ok": bool(user.gate_ok),
        "bot_username": settings.bot_username,
        "app": settings.app_name,
    }


@app.get("/api/raffles")
def list_raffles(db: Db, user: Me):
    rows = list(db.scalars(select(Raffle).order_by(Raffle.id.desc())))
    out = []
    for r in rows:
        settle_spin(db, r)
        if r.status == "draft" and not is_admin(db, user.id):
            continue
        out.append(
            {
                "id": r.id,
                "title": r.title,
                "status": r.status,
                "nft_name": r.nft_name,
                "nft_image": r.nft_image,
                "players": participants_count(db, r.id),
            }
        )
    return {"items": out}


@app.get("/api/raffles/{raffle_id}")
async def get_raffle(raffle_id: int, db: Db, user: Me):
    raffle = db.get(Raffle, raffle_id)
    if raffle is None:
        raise HTTPException(404, "Розыгрыш не найден")
    start = getattr(user, "_start_param", None)
    if raffle.status == "live" and not raffle_closed(raffle):
        bind_referral(db, raffle, user, start)
        if user.gate_ok:
            chats = [c["chat"] for c in channels_of(raffle) if c.get("chat")]
            if not chats and settings.channel_id:
                chats = [settings.channel_id]
            if chats:
                checked = await subscribed_all(user.id, chats)
                if checked is True:
                    admit(db, raffle, user)
                elif checked is False:
                    entry = entry_of(db, raffle.id, user.id)
                    if entry is not None:
                        entry.subscribed = False
                    user.gate_ok = False
                    db.commit()
            elif settings.debug and settings.browser_demo:
                admit(db, raffle, user)
    return raffle_out(db, raffle, user, admin=is_admin(db, user.id))


@app.post("/api/raffles/{raffle_id}/join")
def join_raffle(raffle_id: int, db: Db, user: Me):
    raffle = db.get(Raffle, raffle_id)
    if raffle is None or raffle.status != "live" or raffle_closed(raffle):
        raise HTTPException(400, "Розыгрыш закрыт")
    bind_referral(db, raffle, user, getattr(user, "_start_param", None))
    entry = entry_of(db, raffle.id, user.id)
    if entry is None:
        entry = Entry(raffle_id=raffle.id, user_id=user.id, subscribed=False)
        db.add(entry)
        db.commit()
    return raffle_out(db, raffle, user)


@app.post("/api/raffles/{raffle_id}/check-sub")
async def check_sub(raffle_id: int, db: Db, user: Me):
    raffle = db.get(Raffle, raffle_id)
    if raffle is None:
        raise HTTPException(404, "Розыгрыш не найден")
    if raffle_closed(raffle):
        raise HTTPException(400, "Приём в розыгрыш закрыт")
    entry = entry_of(db, raffle.id, user.id)
    if entry is None:
        raise HTTPException(400, "Сначала войдите в розыгрыш")
    chats = [c["chat"] for c in channels_of(raffle) if c.get("chat")]
    if not chats and settings.channel_id:
        chats = [settings.channel_id]
    if not chats:
        if settings.debug and settings.browser_demo:
            checked = True
        else:
            raise HTTPException(400, "Каналы розыгрыша не заданы")
    else:
        checked = await subscribed_all(user.id, chats)
        if checked is None:
            raise HTTPException(400, "Бот не видит канал. Добавьте бота админом каждого канала.")
    if not checked:
        entry.subscribed = False
        user.gate_ok = False
        db.commit()
        raise HTTPException(400, "Нужна подписка на все каналы")
    entry.subscribed = True
    user.gate_ok = True
    db.commit()
    qualify_referral(db, raffle, user)
    return raffle_out(db, raffle, user)


def admit(db: Session, raffle: Raffle, user: User) -> None:
    if raffle_closed(raffle):
        return
    entry = entry_of(db, raffle.id, user.id)
    if entry is None:
        entry = Entry(raffle_id=raffle.id, user_id=user.id, subscribed=True)
        db.add(entry)
    else:
        entry.subscribed = True
    db.commit()
    qualify_referral(db, raffle, user)


@app.get("/api/prizes")
def my_prizes(db: Db, user: Me):
    rows = list(db.scalars(select(Prize).where(Prize.user_id == user.id).order_by(Prize.id.desc())))
    return {
        "items": [
            {
                "id": p.id,
                "raffle_id": p.raffle_id,
                "name": p.nft_name,
                "image": p.nft_image,
                "collection": p.nft_collection,
                "number": p.nft_number,
            }
            for p in rows
        ]
    }


@app.get("/api/admin/raffles/{raffle_id}/traffic")
def admin_traffic(raffle_id: int, db: Db, admin: Admin):
    raffle = db.get(Raffle, raffle_id)
    if raffle is None:
        raise HTTPException(404, "Розыгрыш не найден")
    return {"items": traffic(db, raffle), "raffle": raffle_out(db, raffle, admin, admin=True)}


@app.post("/api/admin/nft/preview")
async def admin_preview(body: PreviewIn, admin: Admin):
    gift = await resolve_nft(body.url)
    return {"name": gift["name"], "image": gift["image"], "number": gift["number"]}


@app.post("/api/admin/raffles")
async def admin_create(body: RaffleIn, db: Db, admin: Admin):
    gift = await resolve_nft(body.nft_url)
    channels = []
    for ch in body.channels:
        chat = ch.chat.strip()
        url = ch.url.strip()
        if not chat and not url:
            continue
        if not chat and "t.me/" in url:
            chat = "@" + url.rstrip("/").split("t.me/")[-1].split("/")[0]
        channels.append({"chat": chat, "url": url, "title": ch.title.strip() or chat or "Канал"})
    seed, seed_hash = new_seed()
    first = channels[0] if channels else {"chat": "", "url": ""}
    raffle = Raffle(
        title=body.title.strip(),
        channel=first.get("chat") or "",
        channel_url=first.get("url") or "",
        channels_json=json.dumps(channels, ensure_ascii=False),
        nft_url=gift["url"],
        nft_name=gift["name"],
        nft_image=gift["image"],
        nft_collection=gift["collection"],
        nft_number=gift["number"],
        status="draft",
        seed=seed,
        seed_hash=seed_hash,
        ends_at=body.ends_at,
        created_by=admin.id,
    )
    db.add(raffle)
    db.commit()
    db.refresh(raffle)
    return raffle_out(db, raffle, admin, admin=True)


@app.patch("/api/admin/raffles/{raffle_id}/ends")
def admin_ends(raffle_id: int, body: EndsIn, db: Db, admin: Admin):
    raffle = db.get(Raffle, raffle_id)
    if raffle is None:
        raise HTTPException(404, "Розыгрыш не найден")
    if raffle.status not in ("draft", "live"):
        raise HTTPException(400, "Розыгрыш уже закрыт")
    raffle.ends_at = body.ends_at
    db.commit()
    return raffle_out(db, raffle, admin, admin=True)


@app.post("/api/admin/raffles/{raffle_id}/live")
def admin_live(raffle_id: int, db: Db, admin: Admin):
    raffle = db.get(Raffle, raffle_id)
    if raffle is None:
        raise HTTPException(404, "Розыгрыш не найден")
    if raffle.status not in ("draft", "live"):
        raise HTTPException(400, "Этот розыгрыш уже крутится")
    raffle.status = "live"
    db.commit()
    return raffle_out(db, raffle, admin, admin=True)


@app.post("/api/admin/raffles/{raffle_id}/spin")
def admin_spin(raffle_id: int, db: Db, admin: Admin):
    raffle = db.get(Raffle, raffle_id)
    if raffle is None:
        raise HTTPException(404, "Розыгрыш не найден")
    settle_spin(db, raffle)
    if raffle.status != "live":
        raise HTTPException(400, "Крутить можно только открытый розыгрыш")
    rows = board(db, raffle, admin.id)
    winner = pick_winner(raffle, rows)
    if winner is None:
        raise HTTPException(400, "Нет участников с территорией")
    raffle.winner_id = winner
    raffle.status = "spinning"
    raffle.spin_at = utcnow()
    db.commit()
    award(db, raffle, winner)
    return raffle_out(db, raffle, admin, admin=True)


@app.patch("/api/admin/raffles/{raffle_id}/entries/{user_id}")
def admin_odds(raffle_id: int, user_id: int, body: OddsIn, db: Db, admin: Admin):
    raffle = db.get(Raffle, raffle_id)
    entry = entry_of(db, raffle_id, user_id)
    if raffle is None or entry is None:
        raise HTTPException(404, "Участник не найден")
    if raffle.status not in ("draft", "live"):
        raise HTTPException(400, "Шансы уже зафиксированы")
    entry.odds_mult = round(body.odds_mult, 3)
    db.commit()
    return {"ok": True, "weight": weight_preview(db, entry), "odds_mult": entry.odds_mult}


@app.patch("/api/admin/raffles/{raffle_id}/entries/{user_id}/refs")
def admin_refs(raffle_id: int, user_id: int, body: RefsIn, db: Db, admin: Admin):
    raffle = db.get(Raffle, raffle_id)
    entry = entry_of(db, raffle_id, user_id)
    if raffle is None or entry is None:
        raise HTTPException(404, "Участник не найден")
    if raffle.status not in ("draft", "live"):
        raise HTTPException(400, "Розыгрыш уже закрыт")
    entry.bonus_refs = body.bonus_refs
    db.commit()
    return {"ok": True, "bonus_refs": entry.bonus_refs, "weight": weight_preview(db, entry)}


def weight_preview(db: Session, entry: Entry) -> float:
    from app.service import weight_of

    return round(weight_of(db, entry), 3)


@app.post("/api/admin/users/{user_id}/ban")
def admin_ban(user_id: int, body: BanIn, db: Db, admin: Admin):
    if user_id == OWNER_ID:
        raise HTTPException(400, "Владельца нельзя заблокировать")
    user = db.get(User, user_id)
    if user is None:
        user = User(id=user_id, first_name=str(user_id), banned=body.banned)
        db.add(user)
    else:
        user.banned = body.banned
    db.commit()
    return {"ok": True, "user_id": user_id, "banned": user.banned}


@app.get("/api/admin/staff")
def admin_staff(db: Db, admin: Admin):
    rows = list(db.scalars(select(Staff)))
    ids = {OWNER_ID, *(r.user_id for r in rows)}
    return {
        "owner": OWNER_ID,
        "items": [{"user_id": uid, "owner": uid == OWNER_ID} for uid in sorted(ids)],
    }


@app.post("/api/admin/staff")
def admin_add_staff(body: StaffIn, db: Db, owner: Owner):
    if body.user_id == OWNER_ID:
        return {"ok": True}
    if db.get(Staff, body.user_id) is None:
        db.add(Staff(user_id=body.user_id, added_by=owner.id))
        db.commit()
    return {"ok": True}


@app.delete("/api/admin/staff/{user_id}")
def admin_drop_staff(user_id: int, db: Db, owner: Owner):
    row = db.get(Staff, user_id)
    if row is not None:
        db.delete(row)
        db.commit()
    return {"ok": True}


@app.post("/api/admin/broadcast")
async def admin_broadcast(body: BroadcastIn, db: Db, admin: Admin):
    # demo seats are 880011 and 91xxxx–93xxxx; real Telegram ids are sent
    ids = [
        uid
        for uid in db.scalars(select(User.id))
        if uid == OWNER_ID or uid < 800_000 or uid >= 1_000_000_000
    ]
    sent = 0
    failed = 0
    url = f"https://api.telegram.org/bot{settings.bot_token}/sendMessage"
    async with httpx.AsyncClient(timeout=12) as client:
        for uid in ids:
            try:
                res = await client.post(url, json={"chat_id": uid, "text": body.text})
                if res.json().get("ok"):
                    sent += 1
                else:
                    failed += 1
            except Exception:
                failed += 1
    return {"sent": sent, "failed": failed, "total": len(ids)}


_STATIC_CANDIDATES = [
    Path(os.environ["STATIC_DIR"]) if os.environ.get("STATIC_DIR") else Path("/srv/static"),
    Path(__file__).resolve().parents[2] / "static",
    Path(__file__).resolve().parents[2] / "frontend" / "dist",
]
STATIC_DIR = next((p for p in _STATIC_CANDIDATES if p.is_dir() and (p / "index.html").is_file()), None)
if STATIC_DIR is not None:
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/") or full_path in {"health", "docs", "openapi.json"}:
            raise HTTPException(404, "Not found")
        target = STATIC_DIR / full_path
        if full_path and target.is_file():
            return FileResponse(target)
        return FileResponse(STATIC_DIR / "index.html")
