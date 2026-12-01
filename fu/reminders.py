"""Отложенные задачи: «напомни мне вернуться к этому» — сообщение в боте с кнопкой «↩️ Вернуться к этому»."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import db, tg
from .config import CFG


def _all() -> list[dict]:
    return db.kv_get("reminders", []) or []


def _save(items: list[dict]) -> None:
    db.kv_set("reminders", items)


def add(title: str, resume_prompt: str, when: datetime | None = None) -> dict:
    """when — по Дубаю; по умолчанию завтра в 10:00."""
    tz = ZoneInfo(CFG.tz)
    if when is None:
        when = (datetime.now(tz) + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    items = _all()
    rid = max([r["id"] for r in items] or [0]) + 1
    r = {"id": rid, "title": title, "prompt": resume_prompt, "at": when.isoformat(), "status": "wait"}
    items.append(r)
    _save(items)
    return r


def tick(now: datetime | None = None) -> int:
    now = now or datetime.now(ZoneInfo(CFG.tz))
    items, n = _all(), 0
    for r in items:
        if r["status"] == "wait" and datetime.fromisoformat(r["at"]) <= now:
            tg.send(f"⏰ <b>Напоминание</b>: {tg.esc(r['title'])}",
                    [[{"text": "↩️ Вернуться к этому", "callback_data": f"rm:go:{r['id']}"}],
                     [{"text": "⏰ Завтра", "callback_data": f"rm:later:{r['id']}"},
                      {"text": "✖️ Не нужно", "callback_data": f"rm:done:{r['id']}"}]])
            r["status"] = "sent"
            n += 1
    if n:
        _save(items)
    return n


def act(rid: int, action: str) -> str | None:
    """go — вернуть промпт для ассистента; later — перенести на завтра 10:00; done — закрыть."""
    items = _all()
    r = next((x for x in items if x["id"] == rid), None)
    if not r:
        return None
    if action == "later":
        tz = ZoneInfo(CFG.tz)
        r["at"] = (datetime.now(tz) + timedelta(days=1)).replace(hour=10, minute=0, second=0).isoformat()
        r["status"] = "wait"
        _save(items)
        tg.send(f"Ок, напомню завтра в 10:00: {tg.esc(r['title'])}")
        return None
    r["status"] = "done"
    _save(items)
    return r["prompt"] if action == "go" else None
