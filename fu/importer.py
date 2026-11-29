"""Сбор единого списка: переписки WhatsApp (через LLM) + таблица лидов партнёра."""
from __future__ import annotations

import logging
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import db, llm, phones, whatsapp
from .config import CFG
from .store import get_store

log = logging.getLogger(__name__)

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Имя собеседника, как к нему обращаются"},
        "role": {"type": "string", "enum": ["client", "broker", "other"]},
        "lang": {"type": "string", "description": "Язык переписки: ru, en, ar, ..."},
        "interest": {"type": "string", "description": "Что запрашивал: 1-2 строки"},
        "area": {"type": "string", "description": "Районы через запятую (Dubai Marina, JVC, ...) или пусто"},
        "property_type": {"type": "string", "description": "studio / 1BR / 2BR / villa / townhouse / ... или пусто"},
        "budget": {"type": "string", "description": "Бюджет как в переписке, например 'до 1.5M AED', или пусто"},
        "sent": {"type": "string", "description": "Что Аида отправила: брошюры, планировки, sales offer по проектам"},
        "last_topic": {"type": "string", "description": "На чём остановились, 1 строка"},
        "outcome": {"type": "string", "enum": ["open", "not_interested", "asked_not_to_write", "bought", "irrelevant"]},
        "priority": {"type": "integer", "enum": [1, 2, 3], "description": "1 — горячий/перспективный, 3 — слабый"},
        "phone_in_chat": {"type": "string", "description": "Телефон собеседника, если он есть в тексте, иначе пусто"},
    },
    "required": ["name", "role", "lang", "interest", "area", "property_type", "budget", "sent",
                 "last_topic", "outcome", "priority", "phone_in_chat"],
}

EXTRACT_SYSTEM = (
    "Ты помощник брокера по недвижимости в Дубае (Аида). Тебе дают переписку WhatsApp Аиды с одним человеком. "
    "Извлеки факты строго из переписки, ничего не придумывай; если факта нет — пустая строка. "
    "Брокер — это агент другого агентства, который приводит своего клиента; клиент — покупатель/инвестор."
)

OUTCOME_TO_STATUS = {"not_interested": "do_not_contact", "asked_not_to_write": "do_not_contact",
                     "bought": "closed", "irrelevant": "excluded", "open": "new"}


def _my_names() -> list[str]:
    return CFG.my_names or db.kv_get("my_names", []) or []


def extract_profile(chat: whatsapp.Chat) -> dict:
    prompt = (
        f"Название чата: {chat.title}\n"
        f"Последнее сообщение: {chat.last_dt:%Y-%m-%d}\n\n"
        f"Переписка (строки 'Я (Аида)' — это Аида):\n{chat.render(limit_chars=15000)}"
    )
    return llm.ask_json(prompt, EXTRACT_SCHEMA, system=EXTRACT_SYSTEM)


def _chat_row(chat: whatsapp.Chat, prof: dict) -> dict:
    phone = chat.phone or phones.normalize(prof.get("phone_in_chat"), CFG.default_country_code)
    return {
        "key": phone or chat.key,
        "name": prof.get("name") or chat.counterpart(),
        "phone": phone,
        "role": prof.get("role", ""),
        "lang": prof.get("lang", ""),
        "source": "whatsapp",
        "interest": prof.get("interest", ""),
        "area": prof.get("area", ""),
        "property_type": prof.get("property_type", ""),
        "budget": prof.get("budget", ""),
        "sent": prof.get("sent", ""),
        "last_topic": prof.get("last_topic", ""),
        "last_contact": f"{chat.last_dt:%Y-%m-%d}",
        "status": OUTCOME_TO_STATUS.get(prof.get("outcome", "open"), "new"),
        "priority": str(prof.get("priority", 2)),
        "chat_file": f"{chat.key}.txt",
    }


def import_inbox(workers: int = 3) -> dict:
    """Разбирает всё из data/inbox (zip/txt), складывает в data/chats и обновляет таблицу."""
    CFG.ensure_dirs()
    files = sorted(p for p in CFG.inbox_dir.iterdir() if p.is_file() and p.suffix.lower() in (".zip", ".txt"))
    chats: list[whatsapp.Chat] = []
    for f in files:
        try:
            chats.extend(whatsapp.load_file(f, CFG.default_country_code))
        except Exception as e:  # битый архив не должен ронять импорт остальных
            log.exception("не разобрал %s: %s", f, e)
    if not chats:
        return {"files": len(files), "chats": 0, "added": 0, "updated": 0, "errors": 0}

    guessed = whatsapp.mark_mine(chats, _my_names())
    if guessed and not CFG.my_names:
        db.kv_set("my_names", [guessed])

    for c in chats:
        (CFG.chats_dir / f"{c.key}.txt").write_text(c.render(), encoding="utf-8")

    rows, errors = [], 0

    def work(c):
        try:
            return _chat_row(c, extract_profile(c))
        except Exception as e:
            log.error("LLM не разобрал чат %s: %s", c.title, e)
            return None

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(work, chats):
            if r is None:
                errors += 1
            else:
                rows.append(r)

    # из чата обновляем «на чём остановились» и «что отправили» — переписка новее таблицы
    added, updated = get_store().upsert_many(rows, overwrite=("last_topic", "sent"))
    done = CFG.inbox_dir / "done"
    done.mkdir(exist_ok=True)
    for f in files:
        shutil.move(str(f), done / f"{datetime.now():%Y%m%d-%H%M%S}-{f.name}")
    return {"files": len(files), "chats": len(chats), "added": added, "updated": updated,
            "errors": errors, "my_name": guessed or ", ".join(_my_names())}


# ---------- лиды из Google-таблицы партнёра ----------

_LEAD_HEADERS = {
    "name": ["name", "имя", "full name", "client", "клиент", "first name"],
    "phone": ["phone", "телефон", "mobile", "номер", "whatsapp", "contact"],
    "interest": ["comment", "коммент", "message", "сообщ", "project", "проект", "interest", "запрос", "property",
                 "unit", "budget", "бюджет", "note"],
    "date": ["date", "дата", "created", "time", "время"],
}


def map_lead_columns(header: list[str]) -> dict[str, list[int]]:
    m: dict[str, list[int]] = {k: [] for k in _LEAD_HEADERS}
    for i, h in enumerate(header):
        hl = h.strip().lower()
        for field, words in _LEAD_HEADERS.items():
            if any(w in hl for w in words):
                m[field].append(i)
                break
    return m


def _lead_date(s: str) -> str:
    s = s.strip().replace("T", " ")
    first = re.split(r"[ ,]", s)[0] if s else ""
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(first, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    m = re.search(r"\d{4}-\d{2}-\d{2}", s)
    return m.group(0) if m else ""


def leads_rows(values: list[list[str]]) -> list[dict]:
    if not values:
        return []
    header, data = values[0], values[1:]
    cols = map_lead_columns(header)
    rows = []
    for line in data:
        def pick(field):
            return [line[i].strip() for i in cols[field] if i < len(line) and line[i].strip()]
        phone = next((p for p in (phones.normalize(x, CFG.default_country_code) for x in pick("phone")) if p), "")
        if not phone:
            continue
        interest = "; ".join(
            f"{header[i]}: {line[i].strip()}" for i in cols["interest"] if i < len(line) and line[i].strip())
        dates = [d for d in (_lead_date(x) for x in pick("date")) if d]
        rows.append({
            "key": phone, "phone": phone, "name": (pick("name") or [""])[0],
            "role": "client", "source": "lead", "interest": interest[:500],
            "last_contact": dates[0] if dates else "",
        })
    return rows


def import_leads() -> dict:
    if not CFG.leads_sheet_id:
        return {"skipped": "FU_LEADS_SHEET_ID не задан"}
    import gspread

    gc = gspread.service_account(filename=CFG.google_sa_json)
    sh = gc.open_by_key(CFG.leads_sheet_id)
    ws = sh.worksheet(CFG.leads_worksheet) if CFG.leads_worksheet else sh.get_worksheet(0)
    rows = leads_rows(ws.get_all_values())
    added, updated = get_store().upsert_many(rows)
    return {"leads": len(rows), "added": added, "updated": updated}


def import_files(paths: list[Path]) -> None:
    """Скопировать экспорты в inbox (для запуска из командной строки)."""
    CFG.ensure_dirs()
    for p in paths:
        shutil.copy(p, CFG.inbox_dir / p.name)
