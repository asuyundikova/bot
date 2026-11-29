"""Тонкий клиент Telegram Bot API (без тяжёлых фреймворков)."""
from __future__ import annotations

import html
import logging

import requests

from .config import CFG

log = logging.getLogger(__name__)


def api(method: str, **params):
    http_timeout = int(params.get("timeout", 0)) + 30  # для getUpdates timeout — это long-poll Telegram
    r = requests.post(f"https://api.telegram.org/bot{CFG.tg_token}/{method}", json=params, timeout=http_timeout)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"telegram {method}: {data.get('description')}")
    return data["result"]


def send(text: str, buttons: list[list[dict]] | None = None, chat_id: int | None = None, **kw):
    params = {"chat_id": chat_id or CFG.tg_owner_id, "text": text, "parse_mode": "HTML",
              "disable_web_page_preview": True, **kw}
    if buttons:
        params["reply_markup"] = {"inline_keyboard": buttons}
    return api("sendMessage", **params)


def edit(message_id: int, text: str, buttons: list[list[dict]] | None = None, chat_id: int | None = None):
    params = {"chat_id": chat_id or CFG.tg_owner_id, "message_id": message_id, "text": text,
              "parse_mode": "HTML", "disable_web_page_preview": True,
              "reply_markup": {"inline_keyboard": buttons or []}}
    try:
        return api("editMessageText", **params)
    except RuntimeError as e:
        if "not modified" in str(e):
            return None
        raise


def esc(s: str) -> str:
    return html.escape(s or "", quote=False)


def download(file_id: str, dest) -> None:
    info = api("getFile", file_id=file_id)
    url = f"https://api.telegram.org/file/bot{CFG.tg_token}/{info['file_path']}"
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)


COPY_LIMIT = 256  # лимит Telegram для кнопки copy_text


def copy_block(text: str) -> str:
    """Текст для клиента отдельным блоком: одно нажатие копирует только его (у блока есть «Копировать»)."""
    return f"<pre>{esc(text)}</pre>"


def copy_button(text: str) -> list[dict]:
    """Кнопка «Скопировать текст» — если текст влезает в лимит Telegram."""
    if text and len(text) <= COPY_LIMIT:
        return [{"text": "📋 Скопировать текст", "copy_text": {"text": text}}]
    return []
