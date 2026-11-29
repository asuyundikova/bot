"""Локальное состояние на сервере: карточки очереди, прочитанные посты каналов, новости, мелкие настройки."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

from .config import CFG

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch TEXT, key TEXT, name TEXT, phone TEXT,
    text TEXT, news_id TEXT, reason TEXT,
    status TEXT DEFAULT 'pending',   -- pending / sent / replied / stop / skipped / expired
    tg_message_id INTEGER,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS cards_key ON cards(key);
CREATE TABLE IF NOT EXISTS news (
    id TEXT PRIMARY KEY,            -- channel/post_id
    channel TEXT, date TEXT, url TEXT, text TEXT,
    summary TEXT, tags TEXT,        -- tags: JSON {areas, developers, types, budget_min, budget_max, kind}
    relevant INTEGER, used_count INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS seen (id TEXT PRIMARY KEY, created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS channel_state (channel TEXT PRIMARY KEY, last_post_id INTEGER);
"""


@contextmanager
def conn():
    CFG.ensure_dirs()
    c = sqlite3.connect(CFG.db_path, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    try:
        yield c
        c.commit()
    finally:
        c.close()


def kv_get(k: str, default=None):
    with conn() as c:
        row = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return json.loads(row["v"]) if row else default


def kv_set(k: str, v) -> None:
    with conn() as c:
        c.execute("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                  (k, json.dumps(v, ensure_ascii=False)))
