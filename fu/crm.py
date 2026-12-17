"""Westcore CRM через MCP-коннектор Claude Code (`claude -p`).

Данные берутся из сырого результата инструмента (stream-json), а не из пересказа модели.
Читающие вызовы не могут ничего изменить: пишущие инструменты запрещены. Запись (заметка, статус)
вызывается только из кнопок бота — нажатие Аиды на конкретном лиде и есть её «да».
"""
from __future__ import annotations

import json
import logging
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone

from . import db, phones
from .config import CFG

log = logging.getLogger(__name__)

READ_TOOLS = {"my_pipeline", "list_my_leads", "get_lead", "list_my_follow_ups", "list_email_templates",
              "preview_email"}  # preview_email ничего не отправляет
# только по кнопке Аиды (агентам Claude эти инструменты запрещены): заметка, статус, письмо после «Да, отправить»
WRITE_TOOLS = {"add_note", "set_status", "send_email"}
NEVER_TOOLS = {"delete_lead", "reassign_lead", "send_to_page", "set_score",
               "update_lead_details", "schedule_follow_up", "update_follow_up"}

STATUSES = ["New Lead", "No Answer", "Responding", "Good Lead", "Meeting Booked", "Closed", "Bought with Other",
            "Future Investment", "Not Interested", "Not Responding", "Low Budget", "Just Browsing", "Wrong Number",
            "Junk/Agent", "Duplicated"]
# короткие коды для callback_data Telegram (лимит 64 байта)
STATUS_CODES = {"na": "No Answer", "rs": "Responding", "gl": "Good Lead", "mb": "Meeting Booked",
                "fi": "Future Investment", "ni": "Not Interested", "nr": "Not Responding", "lb": "Low Budget",
                "jb": "Just Browsing", "wn": "Wrong Number", "ja": "Junk/Agent", "bo": "Bought with Other"}

# план Б: «живые» статусы в follow-up; план В: свежие New Lead
LIVE = {"Good Lead": 1, "Responding": 1, "Meeting Booked": 1,
        "No Answer": 2, "Not Responding": 2, "Future Investment": 2}
TO_LOCAL_STATUS = {
    "Not Interested": "do_not_contact",
    "Closed": "closed", "Bought with Other": "closed",
    "Wrong Number": "excluded", "Junk/Agent": "excluded", "Duplicated": "excluded",
    "Low Budget": "paused", "Just Browsing": "paused",
}


class CRMError(RuntimeError):
    pass


def tool_name(short: str) -> str:
    return f"{CFG.crm_tool_prefix}{short}"


def _extract_tool_result(stream: str, full_tool: str):
    """Из stream-json достаёт результат первого вызова нужного инструмента."""
    use_ids, denied = set(), []
    for line in stream.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = ev.get("message") or {}
        content = msg.get("content") if isinstance(msg.get("content"), list) else []
        if ev.get("type") == "assistant":
            for c in content:
                if c.get("type") == "tool_use" and c.get("name") == full_tool:
                    use_ids.add(c.get("id"))
        elif ev.get("type") == "user":
            for c in content:
                if c.get("type") != "tool_result" or c.get("tool_use_id") not in use_ids:
                    continue
                raw = c.get("content")
                if isinstance(raw, list):
                    raw = "".join(x.get("text", "") for x in raw if isinstance(x, dict))
                if c.get("is_error"):
                    denied.append(str(raw)[:300])
                    continue
                try:
                    return json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    return {"text": raw}
        elif ev.get("type") == "result" and ev.get("permission_denials"):
            denied.append(json.dumps(ev["permission_denials"])[:300])
    raise CRMError(f"{full_tool}: нет результата" + (f" ({'; '.join(denied)})" if denied else
                                                     " — коннектор CRM не подключён к Claude Code на сервере?"))


def call(short: str, args: dict | None = None, timeout: int = 180, _retry: bool = False) -> dict:
    if short in NEVER_TOOLS or short not in READ_TOOLS | WRITE_TOOLS:
        raise CRMError(f"инструмент {short} боту запрещён")
    full = tool_name(short)
    forbidden = [tool_name(t) for t in (READ_TOOLS | WRITE_TOOLS | NEVER_TOOLS) - {short}]
    args = args or {}
    prompt = (f"Вызови инструмент {full} ровно с этими аргументами (JSON): {json.dumps(args, ensure_ascii=False)}\n"
              "Ничего не меняй в аргументах, других инструментов не вызывай. После результата ответь одним словом: done.")
    cmd = [CFG.claude_bin, "-p", "--output-format", "stream-json", "--verbose", "--tools", "",
           "--no-session-persistence", "--model", CFG.crm_model, "--max-turns", "3",
           "--allowedTools", full, "--disallowedTools", *forbidden]
    with tempfile.TemporaryDirectory(prefix="fu-crm-") as tmp:
        try:
            proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=tmp)
        except subprocess.TimeoutExpired as e:
            raise CRMError(f"{short}: таймаут") from e
    try:
        return _extract_tool_result(proc.stdout, full)
    except CRMError:
        if _retry:
            raise
        return call(short, args, timeout, _retry=True)  # модель иногда отвечает, не вызвав инструмент — пробуем ещё раз


# ---------- чтение ----------

def list_leads(max_pages: int = 30, stop_before: datetime | None = None, **filters) -> list[dict]:
    """Все лиды по фильтру (по 50). stop_before — для sort=newest: дальше не листать."""
    out, offset = [], 0
    for _ in range(max_pages):
        res = call("list_my_leads", {**filters, "limit": 50, "offset": offset})
        leads = res.get("leads") or []
        out.extend(leads)
        if stop_before and leads and _dt(leads[-1].get("inquired_at")) < stop_before:
            break
        if len(leads) < 50 or offset + len(leads) >= int(res.get("total") or 0):
            break
        offset += len(leads)
    return out


def get_lead(lead_id: str) -> dict:
    return call("get_lead", {"lead_id": lead_id})


def follow_ups(status: str = "pending", **kw) -> list[dict]:
    return (call("list_my_follow_ups", {"status": status, **kw}) or {}).get("follow_ups") or []


# ---------- запись (только по кнопке Аиды) ----------

def add_note(lead_id: str, text: str) -> dict:
    return call("add_note", {"lead_id": lead_id, "note": text[:1500]})


def set_status(lead_id: str, status: str) -> dict:
    if status not in STATUSES:
        raise CRMError(f"неизвестный статус {status}")
    return call("set_status", {"lead_id": lead_id, "status": status})


# ---------- преобразование в строки списка контактов ----------

def _dt(s: str | None) -> datetime:
    if not s:
        return datetime.min.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _dubai_date(s: str | None) -> str:
    if not s:
        return ""
    return (_dt(s) + timedelta(hours=4)).strftime("%Y-%m-%d")


def lead_to_row(lead: dict) -> dict:
    status = lead.get("status") or ""
    phone = phones.normalize(lead.get("phone"), CFG.default_country_code)
    note = lead.get("last_note") or {}
    last = note.get("at") or lead.get("inquired_at")
    row = {
        "key": phone or f"crm_{lead['lead_id']}",
        "phone": phone,
        "name": lead.get("name") or "",
        "role": "client",
        "source": "crm",
        "interest": " · ".join(x for x in (lead.get("developer_site"), lead.get("project")) if x),
        "last_topic": (note.get("text") or "")[:300],
        "last_contact": _dubai_date(last),
        "crm_id": lead["lead_id"],
        "crm_status": status,
    }
    if status in TO_LOCAL_STATUS:
        row["status"] = TO_LOCAL_STATUS[status]
    elif status in LIVE:
        row.update(status="active", checked="yes", priority=str(LIVE[status]))
    elif status == "New Lead":
        row.update(status="active", checked="yes", priority="3")
    return row


PROTECTED_LOCAL = {"do_not_contact", "excluded", "closed"}


def sync() -> dict:
    """План Б + В: живые статусы и New Lead за последние FU_CRM_NEW_LEAD_DAYS дней -> список контактов."""
    from .store import get_store

    live = list_leads(status=list(LIVE))
    cutoff = datetime.now(timezone.utc) - timedelta(days=CFG.crm_new_lead_days)
    fresh = [l for l in list_leads(status=["New Lead"], sort="newest", stop_before=cutoff)
             if _dt(l.get("inquired_at")) >= cutoff]
    # закрытые в CRM — чтобы снять с очереди тех, кто уже есть в списке
    closed = list_leads(status=list(TO_LOCAL_STATUS))
    store = get_store()
    existing = {r.get("crm_id"): r for r in store.all() if r.get("crm_id")}
    by_phone = {r["phone"]: r for r in store.all() if r.get("phone")}
    rows = []
    for lead in live + fresh + closed:
        row = lead_to_row(lead)
        cur = existing.get(row["crm_id"]) or by_phone.get(row["phone"])
        if cur is None and lead in closed:
            continue  # не тащим в список тех, с кем работа закончена и кого у нас нет
        if cur and (cur.get("status") in PROTECTED_LOCAL) and row.get("status") not in PROTECTED_LOCAL:
            row.pop("status", None)  # «не писать», поставленное Аидой, CRM не отменяет
        if cur and (cur.get("checked") or "").lower() == "no":
            row.pop("checked", None)
        if cur:
            row["key"] = cur["key"]
        rows.append(row)
    added, updated = store.upsert_many(
        rows, overwrite=("crm_status", "status", "checked", "priority", "last_topic", "crm_id"))
    return {"live": len(live), "new_fresh": len(fresh), "closed_seen": len(closed), "added": added, "updated": updated}


def render_lead_history(lead: dict, limit: int = 12) -> str:
    """Для промпта follow-up: запрос, заметки и таймлайн из CRM."""
    lines = [f"Проект: {lead.get('developer_site')} / {lead.get('project')}; статус CRM: {lead.get('status')}; "
             f"заявка: {_dubai_date(lead.get('inquired_at'))}; страна: {lead.get('country_code') or ''}"]
    if lead.get("inquiry_message"):
        lines.append(f"Сообщение в заявке: {lead['inquiry_message']}")
    for t in (lead.get("timeline") or [])[:limit]:
        lines.append(f"{_dubai_date(t.get('at'))} {t.get('kind')}: {t.get('text') or t.get('note') or ''}")
    return "\n".join(lines)


# ---------- новые лиды и вечернее напоминание ----------

def new_leads_since_last() -> list[dict]:
    """Новые лиды с прошлой проверки. Первый запуск — только запоминает, не шлёт старое."""
    leads = call("list_my_leads", {"status": ["New Lead"], "sort": "newest", "limit": 30}).get("leads") or []
    seen = set(db.kv_get("crm_seen_new", []) or [])
    first_run = not seen
    fresh = [l for l in leads if l["lead_id"] not in seen]
    db.kv_set("crm_seen_new", list(seen | {l["lead_id"] for l in leads})[-500:])
    return [] if first_run else fresh


def stale_new_leads(hours: int = 72) -> list[dict]:
    """Лиды последних дней, у которых статус так и остался New Lead."""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    leads = call("list_my_leads", {"status": ["New Lead"], "sort": "newest", "limit": 30}).get("leads") or []
    return [l for l in leads if _dt(l.get("inquired_at")) >= since]
