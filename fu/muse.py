"""Задания для помощника Аиды в WhatsApp (Muse): бот кладёт задание на её СОБСТВЕННЫЙ номер, отправляет помощник.

Задание сначала приходит Аиде карточкой; на её WhatsApp уходит только после кнопки «Отправить Muse».
Одно задание — один получатель, не больше 10 в день.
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
         lang: str = "en", urgent: bool = False, note: str = "", rg_key: str = "") -> str:
    """Готовит задание и показывает его Аиде карточкой. На WhatsApp уходит только после её кнопки.
    Возвращает '' или причину отказа."""
    from . import tg
    if not daily_post.target():
        return "не знаю твой номер для заданий — скажи «посты дня шли на номер …»"
    body = (body or "").strip()
    if not body:
        return "нет текста сообщения"
    if kind == "group":
        if not (group or "").strip():
            return "не названа группа"
        target = group.strip().lower()
    else:
        phone = normalize(phone, CFG.default_country_code) or ""
        if not phone:
            return "нет номера получателя"
        row = next((r for r in get_store().all() if normalize(r.get("phone"), CFG.default_country_code) == phone), None)
        if row and (row.get("status") or "").lower() in BLOCKED:
            return f"{row.get('name') or phone}: статус «{row.get('status')}» — этому человеку не пишем"
        name = name or (row or {}).get("name", "")
        target = phone
    drafts = db.kv_get("muse_drafts", {}) or {}
    did = str(max([int(k) for k in drafts] or [0]) + 1)
    drafts[did] = {"target": target, "rg_key": rg_key,
                   "text": text(kind, name, phone, group, agency, lang, body, urgent, note)}
    db.kv_set("muse_drafts", dict(list(drafts.items())[-50:]))
    tg.send(f"📨 <b>Задание для Muse</b> — проверь:\n\n<pre>{tg.esc(drafts[did]['text'])}</pre>",
            [[{"text": "✅ Отправить Muse", "callback_data": f"mu:send:{did}"},
              {"text": "✖️ Не надо", "callback_data": f"mu:no:{did}"}]])
    return ""


def send(did: str, now: datetime | None = None) -> str:
    """Нажатие Аиды: кладёт задание в очередь моста на её номер. Возвращает '' или причину отказа."""
    now = now or datetime.now(ZoneInfo(CFG.tz))
    drafts = db.kv_get("muse_drafts", {}) or {}
    d = drafts.get(str(did))
    own = daily_post.target()
    if not d or d.get("sent"):
        return "это задание уже отправлено или устарело"
    if not own or not CFG.wa_send:
        return "отправка через мост выключена или не задан твой номер"
    day = now.date().isoformat()
    today = (db.kv_get("muse_tasks", {}) or {}).get(day) or []
    if d["target"] in today:
        return "этому получателю сегодня задание уже уходило"
    if len(today) >= DAILY:
        return f"на сегодня лимит — {DAILY} получателей"
    rec = {"ref": f"mt{now.strftime('%Y%m%d%H%M%S')}", "phone": own, "approved_at": int(now.timestamp()), "text": d["text"]}
    with wa_live.outbox_for(own).open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    db.kv_set("muse_tasks", {day: today + [d["target"]]})
    d["sent"] = True
    db.kv_set("muse_drafts", drafts)
    if d.get("rg_key"):
        from . import regroup
        regroup.update(d["rg_key"], status="sent", note="через Muse")
    return ""


def next_regroup() -> str:
    """Следующее задание из очереди «вернуть меня в группу»: агентство, где карточка есть, а сообщение не уходило."""
    from . import regroup
    regroup._ensure()
    used = {d.get("rg_key") for d in (db.kv_get("muse_drafts", {}) or {}).values()}
    with db.conn() as c:
        rows = c.execute("SELECT agency_key, agency, phone, text FROM rg_targets WHERE status='card' AND text<>'' "
                         "AND phone<>'' ORDER BY card_at").fetchall()
    for r in rows:
        if r["agency_key"] in used:
            continue
        p = regroup.person(r["phone"]) or {}
        t = regroup.get(r["agency_key"]) or {}
        return task("admin", r["text"], p.get("name", ""), r["phone"], agency=r["agency"],
                    lang=regroup.text_lang(t, p), rg_key=r["agency_key"])
    return "в очереди на возврат в группы нет готовых карточек"
