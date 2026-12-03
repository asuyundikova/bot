"""Порядок в чате: прислать заново только актуальные карточки; стереть сообщения за последние 48 часов."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from . import db, tg
from .config import CFG

log = logging.getLogger(__name__)


def repost_cards() -> dict:
    """Follow-up, ждущие отправки (7 дней); карточки агентов по группам; неотправленные ответы помощника (2 дня)."""
    from . import copilot, queue, regroup
    from .store import get_store
    n = {"followup": 0, "agents": 0, "copilot": 0}
    since7 = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    with db.conn() as c:
        cards = [r["id"] for r in c.execute("SELECT id FROM cards WHERE status='pending' AND created_at>=? ORDER BY id",
                                            (since7,))]
    store = get_store()
    for cid in cards:
        card = queue.get_card(cid)
        queue.post_card(card, store.get(card["key"]))
        n["followup"] += 1
    regroup._ensure()
    with db.conn() as c:
        keys = [r["agency_key"] for r in c.execute("SELECT agency_key FROM rg_targets WHERE status='card'")]
    for k in keys:
        t = regroup.get(k)
        text, btn = regroup.card(t)
        msg = tg.send(text, btn)
        with db.conn() as c:
            c.execute("UPDATE rg_targets SET tg_message_id=? WHERE agency_key=?", (msg["message_id"], k))
        n["agents"] += 1
    copilot._ensure_table()
    since2 = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
    with db.conn() as c:
        drafts = [r["id"] for r in c.execute("SELECT id FROM copilot WHERE status='draft' AND created_at>=? ORDER BY id",
                                             (since2,))]
    for did in drafts:
        copilot.post(copilot.get(did))
        n["copilot"] += 1
    if not any(n.values()):
        tg.send("Актуальных карточек сейчас нет.")
    return n


def clean_recent(last_message_id: int, depth: int = 3000) -> int:
    """Стирает сообщения чата (и бота, и Аиды) за последние 48 ч — старше Telegram ботам удалять не даёт."""
    deleted = 0
    ids = list(range(last_message_id, max(0, last_message_id - depth), -1))
    for i in range(0, len(ids), 100):
        try:
            if tg.api("deleteMessages", chat_id=CFG.tg_owner_id, message_ids=ids[i:i + 100]):
                deleted += len(ids[i:i + 100])
        except Exception as e:  # пачка целиком старше 48 ч или пустая — идём дальше
            log.info("deleteMessages: %s", e)
    return deleted
