"""Задания для помощника Аиды в WhatsApp (Muse): бот кладёт задание на её СОБСТВЕННЫЙ номер, отправляет помощник.

Задание создаётся только по команде Аиды в боте, одно задание — один получатель, не больше 10 в день.
Сам бот получателю ничего не пишет.
"""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from . import daily_post, db, wa_live
from .config import CFG
from .phones import normalize
from .store import get_store

DAILY = 10
BLOCKED = ("do_not_contact", "closed", "excluded", "paused")
KINDS = {"agent": "агент", "client": "клиент", "admin": "админ группы", "group": "в группу"}


def text(kind: str, name: str, phone: str, group: str, agency: str, lang: str, body: str, urgent: bool, note: str = "") -> str:
    to = f"Группа: {group}" if kind == "group" else f"Номер: +{phone}"
    return "\n".join(x for x in [
        "ЗАДАНИЕ", f"Кому: {KINDS.get(kind, 'агент')}", f"Имя: {name or '—'}", to,
        f"Агентство: {agency}" if agency else "", f"Язык: {'русский' if lang == 'ru' else 'английский'}",
        f"Текст: {body}", f"Приоритет: {'срочный' if urgent else 'обычный'}",
        f"Пометка: {note}" if note else ""] if x)


def task(kind: str, body: str, name: str = "", phone: str = "", group: str = "", agency: str = "",
         lang: str = "en", urgent: bool = False, now: datetime | None = None) -> str:
    """Кладёт задание в очередь моста на номер Аиды. Возвращает '' или причину отказа."""
    now = now or datetime.now(ZoneInfo(CFG.tz))
    own = daily_post.target()
    if not own:
        return "не знаю твой номер для заданий — скажи «посты дня шли на номер …»"
    if not CFG.wa_send:
        return "отправка через мост выключена"
    body = (body or "").strip()
    if not body:
        return "нет текста сообщения"
    note = ""
    if kind == "group":
        if not (group or "").strip():
            return "не названа группа"
    else:
        phone = normalize(phone, CFG.default_country_code) or ""
        if not phone:
            return "нет номера получателя"
        row = next((r for r in get_store().all() if normalize(r.get("phone"), CFG.default_country_code) == phone), None)
        if row and (row.get("status") or "").lower() in BLOCKED:
            return f"{row.get('name') or phone}: статус «{row.get('status')}» — этому человеку не пишем"
        name = name or (row or {}).get("name", "")
    day = now.date().isoformat()
    log = db.kv_get("muse_tasks", {}) or {}
    today = log.get(day) or []
    target = group.strip().lower() if kind == "group" else phone
    if target in today:
        return "такое задание сегодня уже отправлено"
    if len(today) >= DAILY:
        return f"на сегодня лимит — {DAILY} получателей"
    rec = {"ref": f"mt{now.strftime('%Y%m%d%H%M%S')}", "phone": own, "approved_at": int(now.timestamp()),
           "text": text(kind, name, phone, group, agency, lang, body, urgent, note)}
    with wa_live.outbox_for(own).open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    db.kv_set("muse_tasks", {day: today + [target]})
    return ""
