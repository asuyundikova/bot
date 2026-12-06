"""Задачи CRM для бота и таймеров: новые лиды в Telegram, вечернее напоминание, синхронизация."""
from __future__ import annotations

import logging

from . import crm, phones, queue, tg

log = logging.getLogger(__name__)


def lead_card(lead: dict, title: str = "🆕 Новый лид") -> tuple[str, list]:
    full = lead
    try:
        full = crm.get_lead(lead["lead_id"])
    except Exception as e:
        log.warning("get_lead: %s", e)
    phone = phones.normalize(full.get("phone"), "971")
    lines = [f"{title}: <b>{tg.esc(full.get('name'))}</b>",
             f"{tg.esc(full.get('developer_site'))} · {tg.esc(full.get('project'))} · {tg.esc(full.get('country_code') or '')}",
             f"📞 {tg.esc(full.get('phone'))}  ✉️ {tg.esc(full.get('email'))}",
             f"Заявка: {tg.esc(crm._dubai_date(full.get('inquired_at')))} · статус: {tg.esc(full.get('status'))}"]
    if full.get("inquiry_message"):
        lines.append(f"<i>{tg.esc(full['inquiry_message'][:400])}</i>")
    note = (full.get("last_note") or {}).get("text")
    if note:
        lines.append(f"Последняя заметка: {tg.esc(note[:200])}")
    buttons = [[{"text": "📲 WhatsApp", "url": phones.wa_link(phone)}]] if phone else []
    buttons += [[{"text": "✍️ Первое сообщение", "callback_data": f"f:{full['lead_id']}"}]]
    buttons += queue.crm_buttons(full["lead_id"])
    return "\n".join(lines), buttons


def watch() -> int:
    with tg.leads():  # карточки клиентов — в Aida Leads
        return _watch()


def _watch() -> int:
    """Каждые 20 минут: новые лиды — сразу Аиде."""
    fresh = crm.new_leads_since_last()
    for lead in reversed(fresh):
        text, btn = lead_card(lead)
        tg.send(text, btn)
    return len(fresh)


def evening() -> dict:
    with tg.leads():  # карточки клиентов — в Aida Leads
        return _evening()


def _evening() -> dict:
    """Вечер: лиды последних 3 дней со статусом New Lead и пропущенные follow-up в CRM."""
    stale = crm.stale_new_leads(72)
    try:
        missed = crm.follow_ups(status="missed")
    except Exception:
        missed = []
    if not stale and not missed:
        tg.system("crm evening: nothing to report")
        return {"stale": 0, "missed": 0}
    tg.system(f"crm evening: stale {len(stale)}, missed {len(missed)}")
    for lead in stale[:10]:
        text, btn = lead_card(lead, "⏳ Статус не обновлён")
        tg.send(text, btn)
    for f in missed[:10]:
        tg.send(f"⏰ Пропущен follow-up: <b>{tg.esc(f.get('lead_name') or f.get('name') or '')}</b> "
                f"{tg.esc(str(f.get('due_at') or f.get('at') or ''))}\n{tg.esc(str(f.get('note') or f.get('text') or ''))[:300]}")
    return {"stale": len(stale), "missed": len(missed)}
