"""Telegraph (сервис Telegram): страница с картинками и текстом, которая открывается во всплывающем окне Telegram
(Instant View). Используется для просмотра письма целиком перед отправкой.
Страница доступна по длинной случайной ссылке — в неё кладём только текст письма и картинки (без email и телефона)."""
from __future__ import annotations

import requests

from . import db

API = "https://api.telegra.ph"


def _token() -> str:
    tok = db.kv_get("telegraph_token")
    if tok:
        return tok
    r = requests.post(f"{API}/createAccount", data={"short_name": "AidaFollowUp", "author_name": "Aida"},
                      timeout=30).json()
    if not r.get("ok"):
        raise RuntimeError(f"telegraph: {r.get('error')}")
    tok = r["result"]["access_token"]
    db.kv_set("telegraph_token", tok)
    return tok


def nodes(text: str, images: list[dict]) -> list:
    """Тема и картинки сверху, затем абзацы письма (ссылки — кликабельные)."""
    out: list = []
    for im in images[:6]:
        fig = [{"tag": "img", "attrs": {"src": im["url"]}}]
        if im.get("caption"):
            fig.append({"tag": "figcaption", "children": [im["caption"][:200]]})
        out.append({"tag": "figure", "children": fig})
    for para in [p for p in text.split("\n\n") if p.strip()]:
        children: list = []
        for i, line in enumerate(para.split("\n")):
            if i:
                children.append({"tag": "br"})
            line = line.strip()
            if line.startswith(("http://", "https://")) and " " not in line:
                children.append({"tag": "a", "attrs": {"href": line}, "children": [line]})
            else:
                children.append(line)
        out.append({"tag": "p", "children": children})
    return out


def page(title: str, text: str, images: list[dict]) -> str:
    import json
    r = requests.post(f"{API}/createPage", data={
        "access_token": _token(), "title": title[:256] or "Email", "author_name": "Aida",
        "content": json.dumps(nodes(text, images), ensure_ascii=False), "return_content": "false"}, timeout=30).json()
    if not r.get("ok"):
        raise RuntimeError(f"telegraph: {r.get('error')}")
    return r["result"]["url"]
