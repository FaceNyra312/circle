"""Telegram Mini App initData: HMAC check and demo signing."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl, urlencode


class InitDataError(ValueError):
    pass


def validate_init_data(init_data: str, bot_token: str, max_age: int = 86400) -> dict:
    try:
        data = dict(parse_qsl(init_data, strict_parsing=True))
    except ValueError:
        raise InitDataError("malformed initData") from None

    received_hash = data.pop("hash", None)
    if not received_hash:
        raise InitDataError("hash is missing")

    check_string = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc_hash = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc_hash, received_hash):
        raise InitDataError("invalid hash")

    try:
        auth_date = int(data.get("auth_date", ""))
    except ValueError:
        raise InitDataError("auth_date is missing") from None
    age = time.time() - auth_date
    if age > max_age or age < -60:
        raise InitDataError("initData expired")

    if "user" not in data:
        raise InitDataError("user is missing")
    try:
        data["user"] = json.loads(data["user"])
    except ValueError:
        raise InitDataError("malformed user") from None
    return data


def sign_init_data(*, bot_token: str, user: dict, start_param: str | None = None) -> str:
    payload = {
        "auth_date": str(int(time.time())),
        "user": json.dumps(user, ensure_ascii=False, separators=(",", ":")),
    }
    if start_param:
        payload["start_param"] = start_param
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(payload.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    payload["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(payload)
