"""Жёсткие правила follow-up: кто может попасть в очередь. Модель это не решает."""
from __future__ import annotations

from datetime import date, datetime

from .config import CFG

BLOCKED_STATUSES = {"do_not_contact", "closed", "excluded", "paused"}


def _d(s: str) -> date | None:
    s = (s or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def why_not(row: dict, today: date | None = None, cfg=CFG) -> str:
    """Пустая строка — можно писать; иначе причина отказа."""
    today = today or date.today()
    status = (row.get("status") or "").strip().lower()
    if status in BLOCKED_STATUSES:
        return f"статус {status}"
    if not row.get("phone"):
        return "нет телефона"
    if cfg.require_checked and (row.get("checked") or "").strip().lower() not in ("yes", "да", "1", "+"):
        return "не проверен"
    for field in ("last_contact", "last_followup"):
        d = _d(row.get(field, ""))
        if d and (today - d).days < cfg.min_days_between:
            return f"{field} {d} — меньше {cfg.min_days_between} дней"
    na = _d(row.get("next_after", ""))
    if na and na > today:
        return f"не раньше {na}"
    try:
        if int(row.get("no_reply_count") or 0) >= cfg.max_followups_without_reply:
            return "много follow-up без ответа"
    except ValueError:
        pass
    return ""


def score(row: dict, today: date | None = None) -> float:
    """Кого брать первым: выше приоритет и дольше тишина (но не «мёртвые» полгода+)."""
    today = today or date.today()
    try:
        pr = int(row.get("priority") or 2)
    except ValueError:
        pr = 2
    last = _d(row.get("last_contact", "")) or _d(row.get("last_followup", ""))
    silence = (today - last).days if last else 60
    # пик интереса — 2..8 недель тишины; дальше плавно ниже
    silence_score = min(silence, 56) - max(0, silence - 120) * 0.1
    broker_bonus = 3 if (row.get("role") or "").startswith("broker") else 0
    return (4 - pr) * 100 + silence_score + broker_bonus  # приоритет важнее давности (план Б раньше В)


def pick(rows: list[dict], limit: int | None = None, today: date | None = None, cfg=CFG) -> list[dict]:
    eligible = [r for r in rows if not why_not(r, today, cfg)]
    eligible.sort(key=lambda r: score(r, today), reverse=True)
    return eligible[: (limit or cfg.batch_size)]
