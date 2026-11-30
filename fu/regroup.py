"""Возврат в группы агентств: админам групп — просьба добавить новый номер Аиды.

5 сообщений в день, по одному в слот (10, 12, 14, 16, 18 по Дубаю), каждому свой текст. Отправляет Аида:
кнопкой «✅ Отправить» → «Да» (через мост) или по ссылке WhatsApp. Ответ админа — сразу Аиде.
"""
from __future__ import annotations

import csv
import io
import json
import logging
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import db, llm, phones, tg
from .config import CFG

log = logging.getLogger(__name__)
SLOTS = (10, 12, 14, 16, 18)  # часы по Дубаю — не больше одного сообщения в слот

LIST_SCHEMA = {"type": "object", "properties": {"admins": {"type": "array", "items": {
    "type": "object", "properties": {
        "name": {"type": "string"}, "phone": {"type": "string"},
        "group": {"type": "string", "description": "Название группы WhatsApp"},
        "agency": {"type": "string", "description": "Агентство, если известно"}},
    "required": ["name", "phone", "group", "agency"]}}}, "required": ["admins"]}

TEXT_SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}


def _ensure():
    with db.conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS regroup (
            phone TEXT PRIMARY KEY, name TEXT, groups TEXT, agencies TEXT,
            status TEXT DEFAULT 'todo',  -- todo / card / queued / sent / replied / skipped / removed
            text TEXT, card_at TEXT, sent_at TEXT, tg_message_id INTEGER)""")


def _file_text(path: Path) -> str:
    suf = path.suffix.lower()
    if suf in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        out = io.StringIO()
        w = csv.writer(out)
        for ws in wb.worksheets:
            w.writerow([f"# лист {ws.title}"])
            for row in ws.iter_rows(values_only=True):
                if any(v is not None for v in row):
                    w.writerow(["" if v is None else v for v in row])
        return out.getvalue()
    return path.read_text(encoding="utf-8", errors="replace")


def import_list(path: str | Path) -> dict:
    """Любой формат списка (Excel, CSV, текст, заметки) -> админы. Claude разбирает структуру."""
    _ensure()
    text = _file_text(Path(path))
    res = llm.ask_json("Из этого списка достань админов групп WhatsApp агентств недвижимости: имя, телефон, "
                       "название группы, агентство. Ничего не выдумывай; нет телефона — пропусти строку.\n\n"
                       + text[:60000], LIST_SCHEMA)
    by_phone: dict[str, dict] = {}
    for a in res.get("admins") or []:
        ph = phones.normalize(a.get("phone"), CFG.default_country_code)
        if not ph:
            continue
        cur = by_phone.setdefault(ph, {"name": a.get("name", ""), "groups": [], "agencies": []})
        if a.get("group") and a["group"] not in cur["groups"]:
            cur["groups"].append(a["group"])
        if a.get("agency") and a["agency"] not in cur["agencies"]:
            cur["agencies"].append(a["agency"])
    added = 0
    with db.conn() as c:
        for ph, a in by_phone.items():
            row = c.execute("SELECT groups, agencies FROM regroup WHERE phone=?", (ph,)).fetchone()
            if row:  # тот же админ в новом файле — дописываем группы
                g = sorted(set(json.loads(row["groups"])) | set(a["groups"]))
                ag = sorted(set(json.loads(row["agencies"])) | set(a["agencies"]))
                c.execute("UPDATE regroup SET groups=?, agencies=? WHERE phone=?",
                          (json.dumps(g, ensure_ascii=False), json.dumps(ag, ensure_ascii=False), ph))
            else:
                c.execute("INSERT INTO regroup(phone, name, groups, agencies) VALUES(?,?,?,?)",
                          (ph, a["name"], json.dumps(a["groups"], ensure_ascii=False),
                           json.dumps(a["agencies"], ensure_ascii=False)))
                added += 1
    return {"admins": len(by_phone), "added": added, "groups": sum(len(a["groups"]) for a in by_phone.values())}


def settings() -> dict:
    return db.kv_get("regroup_settings", {}) or {}


def set_settings(**kw) -> dict:
    s = {**settings(), **{k: v for k, v in kw.items() if v not in (None, "")}}
    db.kv_set("regroup_settings", s)
    return s


def write_text(row: dict) -> str:
    s = settings()
    with db.conn() as c:
        recent = [r["text"] for r in c.execute(
            "SELECT text FROM regroup WHERE text IS NOT NULL ORDER BY card_at DESC LIMIT 8")]
    groups = json.loads(row["groups"])
    agencies = json.loads(row["agencies"])
    prompt = f"""Напиши короткое сообщение в WhatsApp от Аиды (брокер по недвижимости в Дубае) админу группы агентов.
Админ: {row['name'] or 'имя неизвестно'}. Группы: {', '.join(groups)}. Агентство: {', '.join(agencies) or 'неизвестно'}.
Суть: «Это Аида. Мой прежний номер {s.get('old_phone') or '(старый номер)'} заблокировали в WhatsApp, и я выпала из группы.
Пожалуйста, добавьте меня снова с этого номера». Если групп несколько — назови все.
Язык: {s.get('lang') or 'английский, если имя не русское; русский, если русское'}. Тон дружелюбный, 2–3 предложения,
без давления и без рекламы. Текст должен ОТЛИЧАТЬСЯ по словам и построению от этих недавних:
{chr(10).join('- ' + t for t in recent) or 'нет'}"""
    return llm.ask_json(prompt, TEXT_SCHEMA)["text"].strip()


def card(row: dict) -> tuple[str, list]:
    groups = ", ".join(json.loads(row["groups"]))
    head = (f"👥 <b>Вернуть в группу</b>: {tg.esc(row['name'] or '')} +{tg.esc(row['phone'])}\n"
            f"Группы: {tg.esc(groups)}\n\n✍️ Текст (нажми — скопируется):\n{tg.copy_block(row['text'])}")
    st = row["status"]
    if st in ("queued", "sent", "replied", "skipped", "removed"):
        head += {"queued": "\n\n⏳ Отправляется…", "sent": "\n\n✅ Отправлено", "replied": "\n\n💬 Ответил",
                 "skipped": "\n\n⏭ Пропущено", "removed": "\n\n🗑 Убран из списка"}[st]
        return head, []
    rows = [[{"text": "📲 Открыть в WhatsApp", "url": phones.wa_link(row["phone"], row["text"])}]
            + tg.copy_button(row["text"])]
    if CFG.wa_send:
        rows.append([{"text": "✅ Отправить", "callback_data": f"g:send:{row['phone']}"}])
    rows.append([{"text": "✔️ Отправила сама", "callback_data": f"g:done:{row['phone']}"},
                 {"text": "⏭ Пропустить", "callback_data": f"g:skip:{row['phone']}"},
                 {"text": "🗑 Убрать", "callback_data": f"g:del:{row['phone']}"}])
    return head, rows


def get(phone: str) -> dict | None:
    _ensure()
    with db.conn() as c:
        r = c.execute("SELECT * FROM regroup WHERE phone=?", (phone,)).fetchone()
    return dict(r) if r else None


def update(phone: str, **kw) -> dict:
    with db.conn() as c:
        c.execute(f"UPDATE regroup SET {', '.join(k + '=?' for k in kw)} WHERE phone=?", (*kw.values(), phone))
    row = get(phone)
    if row and row.get("tg_message_id"):
        text, btn = card(row)
        tg.edit(row["tg_message_id"], text, btn)
    return row


def tick(now: datetime | None = None) -> str | None:
    """Раз в слот — следующая карточка, если кампания запущена и дневной лимит не выбран."""
    _ensure()
    s = settings()
    if not s.get("active"):
        return None
    now = now or datetime.now(ZoneInfo(CFG.tz))
    if now.hour not in SLOTS:
        return None
    slot = f"{now:%Y-%m-%d}-{now.hour}"
    if db.kv_get("regroup_slot") == slot:
        return None
    day = f"{now:%Y-%m-%d}"
    with db.conn() as c:
        today = c.execute("SELECT count(*) FROM regroup WHERE substr(card_at,1,10)=?", (day,)).fetchone()[0]
        nxt = c.execute("SELECT * FROM regroup WHERE status='todo' ORDER BY rowid LIMIT 1").fetchone()
    db.kv_set("regroup_slot", slot)
    if today >= int(s.get("daily", 5)) or not nxt:
        if not nxt and not db.kv_get("regroup_done_noted"):
            db.kv_set("regroup_done_noted", 1)
            tg.send("👥 Все админы из списка пройдены. Пришли новый список, если появятся ещё.")
        return None
    row = dict(nxt)
    text = write_text(row)
    update(row["phone"], text=text, status="card", card_at=f"{now:%Y-%m-%d %H:%M}")
    row = get(row["phone"])
    t, b = card(row)
    msg = tg.send(t, b)
    update(row["phone"], tg_message_id=msg["message_id"])
    return row["phone"]


def queue_send(phone: str) -> None:
    from . import wa_live
    row = get(phone)
    rec = {"ref": f"cg{phone}", "phone": phone, "text": row["text"], "approved_at": int(datetime.now().timestamp())}
    with (wa_live.wa_dir() / "outbox.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    update(phone, status="queued")


def on_sent(ref: str, ok: bool, error: str = "") -> None:
    if not ref.startswith("cg"):
        return
    phone = ref[2:]
    if ok:
        update(phone, status="sent", sent_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
    else:
        update(phone, status="card")
        tg.send(f"❌ Не отправилось +{tg.esc(phone)}: {tg.esc(error)[:200]}. Можно по кнопке «Открыть в WhatsApp».")


def on_incoming(phone: str, text: str) -> bool:
    """Админ ответил — сообщаем Аиде. True, если номер из кампании."""
    row = get(phone)
    if not row or row["status"] not in ("sent", "card", "queued"):
        return False
    update(phone, status="replied")
    tg.send(f"💬 Админ <b>{tg.esc(row['name'] or phone)}</b> ответил про группы "
            f"{tg.esc(', '.join(json.loads(row['groups'])))}:\n«{tg.esc(text[:500])}»")
    return True


def stats() -> dict:
    _ensure()
    with db.conn() as c:
        return {r["status"]: r["n"] for r in c.execute("SELECT status, count(*) n FROM regroup GROUP BY status")}
