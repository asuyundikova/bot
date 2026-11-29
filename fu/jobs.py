"""Все задачи по расписанию — чтобы запускать их по просьбе («прогони всё») голосом, текстом или из GitHub."""
from __future__ import annotations

import logging
import traceback

from .config import CFG

log = logging.getLogger(__name__)


def _crm_sync():
    from . import crm
    r = crm.sync()
    return f"CRM → список: живых {r['live']}, свежих New Lead {r['new_fresh']}, новых {r['added']}, обновлено {r['updated']}"


def _crm_watch():
    from . import crm_jobs
    return f"Новые лиды CRM: {crm_jobs.watch()}"


def _crm_evening():
    from . import crm_jobs
    r = crm_jobs.evening()
    return f"Вечер CRM: без статуса {r['stale']}, пропущенных follow-up {r['missed']}"


def _news():
    from . import news
    r = news.collect()
    err = f"; ошибки: {'; '.join(r['errors'])}" if r["errors"] else ""
    return f"Новости: новых {r['fetched']}, полезных {r['relevant']}{err}"


def _queue():
    from . import queue
    r = queue.build()
    return f"Очередь follow-up: карточек {r['cards']}" + (f", ошибок {len(r['errors'])}" if r["errors"] else "")


def _report():
    from . import status, tg
    text = status.build()
    tg.send("<pre>" + tg.esc(text[:3800]) + "</pre>")
    return "Отчёт о состоянии отправлен"


JOBS = {
    "crm_sync": ("Обновить список из CRM", _crm_sync, lambda: CFG.crm_enabled),
    "news": ("Собрать новости", _news, lambda: True),
    "crm_watch": ("Проверить новые лиды", _crm_watch, lambda: CFG.crm_enabled),
    "crm_evening": ("Вечернее напоминание CRM", _crm_evening, lambda: CFG.crm_enabled),
    "queue": ("Собрать очередь follow-up", _queue, lambda: True),
    "report": ("Отчёт о состоянии", _report, lambda: True),
}
ALL = ["crm_sync", "news", "crm_watch", "crm_evening", "queue", "report"]


def run(names: list[str]) -> list[str]:
    """Запускает задачи по очереди; ошибка одной не останавливает остальные."""
    if "all" in names:
        names = ALL
    out = []
    for n in names:
        if n not in JOBS:
            out.append(f"❔ {n}: нет такой задачи")
            continue
        title, fn, enabled = JOBS[n]
        if not enabled():
            out.append(f"⏸ {title}: выключено в настройках")
            continue
        try:
            out.append(f"✅ {fn()}")
        except Exception as e:
            log.error("job %s: %s", n, traceback.format_exc())
            out.append(f"❌ {title}: {str(e)[:200]}")
    return out
