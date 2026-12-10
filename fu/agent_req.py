"""Запросы агентов в WhatsApp: «пришли брошюру / layout / прайс / инфо по проекту X».

Дёшево: что просят и по какому проекту — по ключевым словам и названиям папок (без ИИ); файлы — из папки материалов
застройщика (кеш на сервере); write-up — один раз на проект. Аиде приходит карточка «готово к отправке»,
уходит только после её «✅ Отправить» (это и есть её «ок»): файлы + короткий текст через WhatsApp-мост.
"""
from __future__ import annotations

import json
import logging
import re
import time

from . import db, phones, tg
from .config import CFG

log = logging.getLogger(__name__)

KINDS = {
    "brochure": re.compile(r"brochure|брош[юу]р|presentation|презентац|catalog", re.I),
    "layout": re.compile(r"layouts?|floor\s*plans?|unit\s*plans?|планиров", re.I),
    "price": re.compile(r"price|прайс|availab|наличи|payment\s*plan|план\w* оплат|inventory", re.I),
    "offer": re.compile(r"sales\s*offer|\boffer\b|оффер|sales\s*proposal|quotation", re.I),
    "info": re.compile(r"write[\s-]?up|details|\binfo\b|information|информац|fact\s*sheet|описани|подробн", re.I),
}
LABEL = {"brochure": "📘", "layout": "📐", "price": "💰"}
WORD = {"en": {"brochure": "the brochure", "layout": "the floor plans", "price": "the price list / payment plan"},
        "ru": {"brochure": "брошюра", "layout": "планировки", "price": "прайс / план оплаты"}}


_AGENT_HINT = re.compile(r"\bmy client|\bour client|for (a|my) client|мо(й|его|ему) клиент|для клиента|\bbroker\b|\bagent\b|"
                         r"агент|брокер|agency|агентств", re.I)


def known_agent(phone: str, row: dict | None, text: str) -> bool:
    """Автоматически отвечаем только тем, про кого понятно, что это агент: из справочника/контактов агентов,
    помечен брокером или сам пишет про своего клиента. Незнакомым — только через «ок» Аиды."""
    from . import regroup
    regroup._ensure()
    with db.conn() as c:
        if c.execute("SELECT 1 FROM rg_people WHERE phone=?", (phone,)).fetchone():
            return True
    return bool((row and row.get("role") == "broker") or _AGENT_HINT.search(text or ""))


def _auto_quota() -> bool:
    key = f"agent_auto:{time.strftime('%Y-%m-%d')}"
    n = db.kv_get(key, 0) or 0
    if n >= CFG.agent_auto_daily:
        return False
    db.kv_set(key, n + 1)
    return True


def detect(text: str) -> set[str]:
    return {k for k, rx in KINDS.items() if rx.search(text or "")}


def _ensure():
    with db.conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS agent_reqs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, phone TEXT, name TEXT, agency TEXT, text_in TEXT, kinds TEXT,
            project TEXT, files TEXT, reply TEXT, note TEXT, status TEXT DEFAULT 'card', tg_message_id INTEGER,
            created_at TEXT DEFAULT (datetime('now','localtime')))""")


def get(rid: int) -> dict | None:
    _ensure()
    with db.conn() as c:
        r = c.execute("SELECT * FROM agent_reqs WHERE id=?", (rid,)).fetchone()
    return dict(r) if r else None


def _set(rid: int, **kw) -> dict:
    with db.conn() as c:
        c.execute(f"UPDATE agent_reqs SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), rid))
    return get(rid)


def is_request(text: str) -> bool:
    return bool(detect(text))


def handle(ev: dict, phone: str, row: dict | None) -> bool:
    """Входящее сообщение не-клиента. True — это запрос материалов, карточка готовится."""
    if row and (row.get("crm_id") or row.get("role") != "broker"):
        return False  # человек из списка клиентов — им занимается помощник (Aida Leads)
    if not is_request(ev.get("text", "")):
        return False
    last = db.kv_get(f"agent_req_at:{phone}", 0) or 0
    pending = db.kv_get(f"agent_req_text:{phone}", "") if time.time() - last < 600 else ""
    db.kv_set(f"agent_req_at:{phone}", time.time())
    db.kv_set(f"agent_req_text:{phone}", (pending + "\n" + ev["text"]).strip()[-1500:])
    if pending:
        return True  # дописывает к тому же запросу — карточка уже готовится/есть; текст учтён при правке
    tg.spawn(_safe_build, phone, ev.get("name", ""), ev["text"], known_agent(phone, row, ev["text"]))
    return True


def _safe_build(phone: str, wa_name: str, text: str, is_agent: bool = False) -> None:
    try:
        build(phone, wa_name, text, is_agent)
    except Exception as e:
        log.exception("agent request")
        tg.system(f"agent request failed for {phone}: {str(e)[:300]}")


def reply_text(lang: str, first: str, project: str, sent_kinds: list[str], missing: list[str], writeup: str,
               offer: bool = False) -> str:
    hi = (f"Hi {first}," if first else "Hi,") if lang == "en" else (f"{first}, добрый день!" if first else "Добрый день!")
    if not project:
        return (f"{hi} sure! Which project do you need it for?" if lang == "en"
                else f"{hi} Конечно. По какому проекту нужно?")
    parts = []
    if sent_kinds:
        what = " and ".join(WORD[lang][k] for k in sent_kinds) if lang == "en" else ", ".join(WORD[lang][k] for k in sent_kinds)
        parts.append(f"{hi} here is {what} for {project}." if lang == "en" else f"{hi} Отправляю по {project}: {what}.")
    else:
        parts.append(hi)
    if writeup:
        parts.append(writeup)
    if missing:
        m = ", ".join(WORD[lang][k] for k in missing)
        parts.append(f"I'll send {m} shortly." if lang == "en" else f"Чуть позже пришлю: {m}.")
    if offer:  # sales offer готовит Аида сама — уточняем, под что
        parts.append("For the sales offer: which unit type and budget is your client looking at? I'll prepare it "
                     "and send it over shortly." if lang == "en"
                     else "По sales offer: какой тип юнита и бюджет у клиента? Подготовлю и пришлю.")
    else:
        parts.append("Let me know if you need availability or a sales offer for your client." if lang == "en"
                     else "Если нужно наличие или sales offer под клиента — напишите.")
    return "\n\n".join(parts)


def build(phone: str, wa_name: str, text: str, is_agent: bool = False) -> int:
    from . import materials, regroup
    _ensure()
    regroup._ensure()
    person = regroup.person(phone)
    name = person.get("name") or wa_name or ""
    kinds = detect(text)
    folder = materials.match_in_text(text) or (db.kv_get(f"agent_last_project:{phone}", "") or "")
    project = materials.project_name(folder) if folder else ""
    files, note, writeup = [], "", ""
    if folder:
        db.kv_set(f"agent_last_project:{phone}", folder)
        try:
            files = materials.fetch(folder, kinds - {"info", "offer"})
            if "info" in kinds:
                writeup = materials.cached_writeup(folder).get("client_text", "")
        except Exception as e:
            note = f"материалы не открылись: {str(e)[:150]}"
    elif not materials.link():
        note = "ссылка на папку материалов не задана — пришли её боту"
    else:
        note = "проект в сообщении не распознан — спрошу, какой нужен"
    got = [k for k in ("brochure", "layout", "price") if any(f["kind"] == k for f in files)]
    missing = [k for k in ("brochure", "layout", "price") if k in kinds and k not in got] if folder else []
    if missing and not note:
        note = "в папке не нашла: " + ", ".join(WORD["ru"][k] for k in missing)
    lang = "ru" if re.search(r"[а-яё]", text, re.I) else "en"
    offer = "offer" in kinds
    if offer:
        note = (note + "; " if note else "") + "просит sales offer — его готовишь ты"
    reply = reply_text(lang, name.split()[0] if name else "", project, got, missing, writeup, offer)
    with db.conn() as c:
        rid = c.execute("INSERT INTO agent_reqs(phone,name,agency,text_in,kinds,project,files,reply,note) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (phone, name, person.get("agency", ""), text[:1500], json.dumps(sorted(kinds)), project,
                         json.dumps(files, ensure_ascii=False), reply, note)).lastrowid
    post(rid)
    # автомат: знакомый агент, проект понятен, всё запрошенное найдено, sales offer не просят
    simple = bool(folder) and not missing and not offer and (files or writeup) and "не открылись" not in note
    if CFG.agent_auto and CFG.wa_send and is_agent and simple and _auto_quota():
        _set(rid, note=(note + "; " if note else "") + "🤖 отправлено автоматически")
        approve(rid)
    return rid


def card(r: dict) -> tuple[str, list]:
    files = json.loads(r["files"] or "[]")
    e = tg.esc
    who = f"<b>{e(r['name'] or 'Агент')}</b>" + (f" ({e(r['agency'])})" if r.get("agency") else "") + f" +{e(r['phone'])}"
    lines = [f"🏢 Запрос агента: {who}", f"«{e(r['text_in'][:400])}»", ""]
    lines.append(f"Проект: <b>{e(r['project'] or 'не определён')}</b>")
    if files:
        lines.append("Отправлю файлы: " + ", ".join(f"{LABEL.get(f['kind'], '📎')} {e(f['name'])}" for f in files))
    if r.get("note"):
        lines.append(f"<i>{e(r['note'])}</i>")
    lines.append(f"\n✍️ Текст (нажми — скопируется):\n{tg.copy_block(r['reply'])}")
    st = r["status"]
    if st != "card":
        lines.append({"queued": "\n⏳ Отправляется…", "sent": "\n✅ Отправлено", "skipped": "\n⏭ Пропущено",
                      "failed": "\n❌ Не отправилось"}.get(st, ""))
        if st != "failed":
            return "\n".join(lines), []
    rid = r["id"]
    rows = []
    if CFG.wa_send:
        rows.append([{"text": "✅ Отправить" + (f" ({len(files)} файл. + текст)" if files else ""),
                      "callback_data": f"q:send:{rid}"}])
    rows.append([{"text": "💬 Открыть в WhatsApp", "url": phones.wa_link(r["phone"], r["reply"])}])
    rows.append([{"text": "✏️ Свой текст", "callback_data": f"q:edit:{rid}"},
                 {"text": "⏭ Пропустить", "callback_data": f"q:skip:{rid}"}])
    return "\n".join(lines), rows


def post(rid: int) -> None:
    r = get(rid)
    text, btn = card(r)
    msg = tg.send(text, btn)
    _set(rid, tg_message_id=msg["message_id"])


def refresh(rid: int) -> None:
    r = get(rid)
    if r and r.get("tg_message_id"):
        text, btn = card(r)
        tg.edit(r["tg_message_id"], text, btn)


def approve(rid: int) -> None:
    """«✅ Отправить» — ок Аиды: файлы и текст уходят через мост (с его лимитами)."""
    from . import wa_live
    r = get(rid)
    if r["status"] not in ("card", "failed"):
        return
    rec = {"ref": f"ar{rid}", "phone": r["phone"], "text": r["reply"], "approved_at": int(time.time()),
           "files": [{"path": f["path"], "name": f["name"]} for f in json.loads(r["files"] or "[]")]}
    with (wa_live.wa_dir() / "outbox.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    _set(rid, status="queued")
    refresh(rid)


def on_sent(ref: str, ok: bool, error: str = "") -> None:
    if not ref.startswith("ar"):
        return
    rid = int(ref[2:])
    _set(rid, status="sent" if ok else "failed", **({} if ok else {"note": f"не отправилось: {error[:150]}"}))
    refresh(rid)
