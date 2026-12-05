"""Traffic quality for a referral. Score is 0..1 and becomes ticket weight."""
from __future__ import annotations

from datetime import datetime, timezone

from app.models import User


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def score_referral(
    referee: User,
    *,
    burst: int,
    joined_after_sec: float | None,
    referrer_id: int,
) -> tuple[float, list[str]]:
    flags: list[str] = []
    score = 1.0

    if referee.id == referrer_id:
        return 0.0, ["self"]

    if not referee.username:
        score -= 0.18
        flags.append("no_username")
    if not referee.photo_url:
        score -= 0.12
        flags.append("no_photo")
    if referee.is_premium:
        score += 0.08
        flags.append("premium")
    if not referee.language_code:
        score -= 0.06
        flags.append("no_lang")

    # Fresh Telegram ids sit in a high band; empty farm accounts cluster there.
    if referee.id >= 7_000_000_000 and not referee.username and not referee.photo_url:
        score -= 0.22
        flags.append("fresh_empty")

    if joined_after_sec is not None and joined_after_sec < 8:
        score -= 0.2
        flags.append("instant_join")

    if burst >= 10:
        score *= 0.25
        flags.append("burst_10")
    elif burst >= 6:
        score *= 0.45
        flags.append("burst_6")
    elif burst >= 4:
        score *= 0.7
        flags.append("burst_4")

    created = _aware(referee.created_at)
    if created is not None:
        age_h = (datetime.now(timezone.utc) - created).total_seconds() / 3600
        if age_h < 0.05 and not referee.username:
            score -= 0.1
            flags.append("brand_new")

    score = max(0.05, min(1.12, score))
    if score < 0.35:
        flags.append("low")
    elif score >= 0.9:
        flags.append("clean")
    return round(score, 3), flags
