from __future__ import annotations

import re

import httpx
from fastapi import HTTPException

_META = re.compile(
    r'<meta[^>]+(?:property|name)=["\']([^"\']+)["\'][^>]+content=["\']([^"\']+)["\']'
    r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']([^"\']+)["\']',
    re.I,
)


async def resolve_nft(url: str) -> dict:
    link = url.strip()
    if not link.startswith("http"):
        raise HTTPException(400, "Нужна ссылка на NFT")
    try:
        async with httpx.AsyncClient(
            timeout=14,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 CircleRaffle"},
        ) as client:
            res = await client.get(link)
            html = res.text
    except Exception:
        raise HTTPException(400, "Ссылка на NFT не открылась") from None

    meta: dict[str, str] = {}
    for a, b, c, d in _META.findall(html):
        key = (a or d).lower()
        val = b or c
        if key and val and key not in meta:
            meta[key] = val

    image = meta.get("og:image") or meta.get("twitter:image") or ""
    title = meta.get("og:title") or meta.get("twitter:title") or "NFT"
    if image.startswith("//"):
        image = "https:" + image
    if not image:
        raise HTTPException(400, "По ссылке нет картинки подарка")

    number = 1
    found = re.search(r"-(\d+)/?(?:\?|$)", link)
    if found:
        number = int(found.group(1))
    return {"name": title[:160], "image": image, "number": number, "collection": title[:80], "url": link}
