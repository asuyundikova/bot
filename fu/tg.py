"""Тонкий клиент Telegram Bot API (без тяжёлых фреймворков)."""
from __future__ import annotations

import contextvars
import html
import logging
import threading
from contextlib import contextmanager

import requests

from .config import CFG

log = logging.getLogger(__name__)


# Два бота-«окна»: main — Aida Follow Up (агенты, команды), leads — Aida Leads (всё про клиентов).
_bot = contextvars.ContextVar("fu_bot", default="main")


def _token() -> str:
    return CFG.tg_leads_token if _bot.get() == "leads" and CFG.tg_leads_token else CFG.tg_token


@contextmanager
def leads():
    """Всё, что отправлено внутри, идёт в бот Aida Leads (если он подключён; иначе — в основной)."""
    tok = _bot.set("leads")
    try:
        yield
    finally:
        _bot.reset(tok)


def spawn(target, *args) -> None:
    """Фоновый поток, который отвечает в тот же бот, откуда пришла просьба."""
    ctx = contextvars.copy_context()
    threading.Thread(target=lambda: ctx.run(target, *args), daemon=True).start()


def api(method: str, **params):
    http_timeout = int(params.get("timeout", 0)) + 30  # для getUpdates timeout — это long-poll Telegram
    r = requests.post(f"https://api.telegram.org/bot{_token()}/{method}", json=params, timeout=http_timeout)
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
        # карточка могла быть прислана другим ботом или устареть — это не ошибка
        if any(x in str(e) for x in ("not modified", "message to edit not found", "can't be edited")):
            return None
        raise


def esc(s: str) -> str:
    return html.escape(s or "", quote=False)


def download(file_id: str, dest) -> None:
    info = api("getFile", file_id=file_id)
    url = f"https://api.telegram.org/file/bot{_token()}/{info['file_path']}"
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)


COPY_LIMIT = 256  # лимит Telegram для кнопки copy_text


def copy_block(text: str) -> str:
    """Текст для клиента как ключ в BotFather (<code>): одно нажатие по нему копирует только его."""
    return f"<code>{esc(text)}</code>"


def copy_button(text: str) -> list[dict]:
    """Кнопка «Скопировать текст» — если текст влезает в лимит Telegram."""
    if text and len(text) <= COPY_LIMIT:
        return [{"text": "📋 Скопировать текст", "copy_text": {"text": text}}]
    return []


def send_file(path, caption: str = "", chat_id: int | None = None):
    """Файл документом (брошюра, планировки). Лимит Telegram для бота — 50 МБ."""
    with open(path, "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{_token()}/sendDocument",
                          data={"chat_id": chat_id or CFG.tg_owner_id, "caption": caption[:1000], "parse_mode": "HTML"},
                          files={"document": (getattr(path, "name", str(path)).split("/")[-1], f)}, timeout=300)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"telegram sendDocument: {data.get('description')}")
    return data["result"]


def send_voice(path, caption: str = "", chat_id: int | None = None):
    """Голосовое сообщение (OGG/Opus) — урок, который можно слушать."""
    with open(path, "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{_token()}/sendVoice",
                          data={"chat_id": chat_id or CFG.tg_owner_id, "caption": caption[:1000]},
                          files={"voice": ("lesson.ogg", f, "audio/ogg")}, timeout=300)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"telegram sendVoice: {data.get('description')}")
    return data["result"]


def send_photos(paths: list, caption: str = "", chat_id: int | None = None):
    """До 10 картинок альбомом (каждая до 10 МБ)."""
    paths = list(paths)[:10]
    if not paths:
        return None
    files, media = {}, []
    for i, p in enumerate(paths):
        key = f"p{i}"
        files[key] = open(p, "rb")
        media.append({"type": "photo", "media": f"attach://{key}", **({"caption": caption[:1000]} if i == 0 and caption else {})})
    try:
        r = requests.post(f"https://api.telegram.org/bot{_token()}/sendMediaGroup",
                          data={"chat_id": chat_id or CFG.tg_owner_id, "media": __import__("json").dumps(media)},
                          files=files, timeout=300)
    finally:
        for f in files.values():
            f.close()
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"telegram sendMediaGroup: {data.get('description')}")
    return data["result"]


def system(text: str) -> None:
    """Служебное сообщение — НЕ в чат Аиды (там только карточки и ответы на её просьбы), а в журнал сервера.
    Журнал попадает в отчёт vps-status, его читает Claude."""
    import datetime

    from .config import CFG as _C
    try:
        _C.data_dir.mkdir(parents=True, exist_ok=True)
        with (_C.data_dir / "system.log").open("a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M} {text.replace(chr(10), ' | ')}\n")
    except OSError:
        pass
    log.info("system: %s", text)
