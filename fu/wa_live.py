"""События WhatsApp-моста (wa/bridge.mjs) -> переписки, авто-отметки карточек, уведомления, разбор истории.

Мост только читает. Здесь тоже ничего не отправляется в WhatsApp — только Аиде в Telegram.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from . import db, tg, whatsapp
from .config import CFG
from .store import get_store

log = logging.getLogger(__name__)
LIVE_WINDOW = 2 * 3600  # сообщения моложе 2 часов считаем «сейчас»


def wa_dir(inst: str = "") -> Path:
    """Папка моста. inst='' — основной номер (data/wa), '2' — второй (data/wa2). Переписки общие: data/wa/chats."""
    main = CFG.data_dir / "wa"
    (main / "chats").mkdir(parents=True, exist_ok=True)
    if not inst:
        return main
    d = CFG.data_dir / f"wa{inst}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def instances() -> list[str]:
    return [""] + (["2"] if CFG.wa_phone2 or (CFG.data_dir / "wa2" / "events.jsonl").exists() else [])


def outbox_for(phone: str) -> Path:
    """Отвечаем с того номера, на который человек писал (последним)."""
    inst = db.kv_get(f"wa_via:{phone}", "") or ""
    return wa_dir(inst if inst in instances() else "") / "outbox.jsonl"


def _ensure_tables():
    with db.conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS wa_lid (lid TEXT PRIMARY KEY, phone TEXT);
        CREATE TABLE IF NOT EXISTS wa_name (phone TEXT PRIMARY KEY, name TEXT);
        """)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", (s or "").lower())).strip()


def similar(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a in b or b in a:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


# ---------- хранение переписок ----------

def _chat_key(rec: dict) -> str:
    if rec.get("phone"):
        return rec["phone"]
    lid = rec.get("jid", "")
    _ensure_tables()
    with db.conn() as c:
        row = c.execute("SELECT phone FROM wa_lid WHERE lid=?", (lid,)).fetchone()
    return row["phone"] if row and row["phone"] else "lid_" + lid.split("@")[0]


def _load_chat(key: str) -> list[dict]:
    p = wa_dir() / "chats" / f"{key}.jsonl"
    if not p.exists():
        return []
    seen, out = set(), []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r["id"] in seen:
            continue
        seen.add(r["id"])
        out.append(r)
    out.sort(key=lambda r: r["ts"])
    return out


def _name(phone: str) -> str:
    _ensure_tables()
    with db.conn() as c:
        row = c.execute("SELECT name FROM wa_name WHERE phone=?", (phone,)).fetchone()
    return row["name"] if row else ""


def to_chat(key: str) -> whatsapp.Chat | None:
    recs = _load_chat(key)
    if not recs:
        return None
    name = _name(key) or next((r["name"] for r in reversed(recs) if r.get("name")), "") or f"+{key}"
    chat = whatsapp.Chat(title=name, source_file="whatsapp-bridge", phone=key if key.isdigit() else "")
    for r in recs:
        chat.messages.append(whatsapp.Msg(dt=datetime.fromtimestamp(r["ts"]), sender="Я" if r["fromMe"] else name,
                                          text=r["text"], mine=bool(r["fromMe"])))
    return chat


def _render(key: str) -> None:
    chat = to_chat(key)
    if chat:
        (CFG.chats_dir / f"{key}.txt").write_text(chat.render(), encoding="utf-8")


# ---------- приём событий ----------

def ingest(now: float | None = None) -> dict:
    """Забирает новые события всех мостов (основной номер и второй). Безопасно вызывать часто."""
    total: dict = {"new": 0}
    for inst in instances():
        for k, v in _ingest_one(inst, now).items():
            total[k] = (total.get(k, 0) + v) if isinstance(v, int) and not isinstance(v, bool) else v
    return total


def _ingest_one(inst: str, now: float | None = None) -> dict:
    _ensure_tables()
    CFG.ensure_dirs()
    events = wa_dir(inst) / "events.jsonl"
    if not events.exists():
        return {"new": 0}
    now = now or datetime.now().timestamp()
    offset = db.kv_get(f"wa_offset{inst}", 0) or 0
    size = events.stat().st_size
    if size < offset:  # файл пересоздали
        offset = 0
    stats = {"new": 0, "live": 0, "history": 0, "replied": 0, "sent": 0, "unknown": 0}
    touched: set[str] = set()
    with events.open("rb") as f:
        f.seek(offset)
        data = f.read()
    last_nl = data.rfind(b"\n")
    if last_nl < 0:
        return stats
    chunk, offset = data[: last_nl + 1], offset + last_nl + 1
    msgs = []
    for raw in chunk.decode("utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(raw)
        except json.JSONDecodeError:
            continue
        t = ev.get("t")
        if t == "lid" and ev.get("phone"):
            with db.conn() as c:
                c.execute("INSERT OR REPLACE INTO wa_lid VALUES(?,?)", (ev["lid"], ev["phone"]))
        elif t == "contact" and ev.get("phone") and ev.get("name"):
            with db.conn() as c:
                c.execute("INSERT OR REPLACE INTO wa_name VALUES(?,?)", (ev["phone"], ev["name"]))
        elif t == "status":
            db.kv_set(f"wa_status{inst}", ev)
        elif t == "history" and ev.get("isLatest"):
            db.kv_set(f"wa_history_done{inst}", ev.get("ts"))
            stats["history_done"] = True
        elif t == "msg":
            msgs.append(ev)
        elif t == "groups":
            from . import regroup
            try:
                regroup.set_joined_groups(ev.get("subjects") or [], inst)
                from . import agencies
                if agencies.stats():  # отметки в списке агентств — по свежему списку групп
                    agencies.mark_groups()
            except Exception as e:
                log.warning("groups: %s", e)
        elif t == "sent":
            from . import copilot
            try:
                from . import regroup
                regroup.on_sent(ev.get("ref", ""), bool(ev.get("ok")), ev.get("error", ""))
                from . import agent_req
                agent_req.on_sent(ev.get("ref", ""), bool(ev.get("ok")), ev.get("error", ""))
                copilot.on_sent(ev.get("ref", ""), bool(ev.get("ok")), ev.get("error", ""))
            except Exception as e:
                log.warning("on_sent: %s", e)
    for ev in msgs:
        key = _chat_key(ev)
        p = wa_dir() / "chats" / f"{key}.jsonl"
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        touched.add(key)
        stats["new"] += 1
        if ev["kind"] != "history" and key.isdigit():
            db.kv_set(f"wa_via:{key}", inst)  # с какого номера идёт переписка — с него и отвечаем
        if ev.get("name") and not ev["fromMe"] and key.isdigit():
            with db.conn() as c:
                c.execute("INSERT OR IGNORE INTO wa_name VALUES(?,?)", (key, ev["name"]))
        if ev["kind"] == "history":
            stats["history"] += 1
        elif now - ev.get("ts", 0) <= LIVE_WINDOW:
            stats["live"] += 1
            _on_live(ev, key, stats)
    for key in touched:
        _render(key)
    db.kv_set(f"wa_offset{inst}", offset)
    if stats.get("history_done"):
        n = len(list((wa_dir() / "chats").glob("*.jsonl")))
        tg.system(f"WhatsApp history loaded: {n} chats")
    return stats


def _cards_for(key: str, statuses: tuple[str, ...], days: int = 21) -> list[dict]:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    q = ",".join("?" * len(statuses))
    with db.conn() as c:
        rows = c.execute(f"SELECT id FROM cards WHERE key=? AND status IN ({q}) AND created_at>=? ORDER BY id DESC",
                         (key, *statuses, since)).fetchall()
    from . import queue
    return [queue.get_card(r["id"]) for r in rows]


def _on_live(ev: dict, key: str, stats: dict) -> None:
    from . import queue

    from . import copilot, regroup

    if not ev["fromMe"] and key.isdigit() and regroup.on_incoming(key, ev["text"]):
        return  # ответ админа группы — Аиде сообщили, разбор помощника не нужен
    store = get_store()
    row = store.get(key) or next((r for r in store.all() if r.get("phone") == key), None)
    if not ev["fromMe"] and key.isdigit():
        from . import agent_req
        if agent_req.handle(ev, key, row):
            return  # агент просит материалы — карточка с готовым ответом в основном боте
    if ev["fromMe"]:
        copilot.cancel_if_answered(key)
    elif key.isdigit() and not (row and row.get("status") == "excluded"):
        copilot.schedule(key, ev["text"], ev.get("ts", 0))  # разбор после паузы, если Аида не ответит сама
    if ev["fromMe"]:
        # Аида отправила с телефона: если это текст карточки — отмечаем «Отправила» сами
        for card in _cards_for(row["key"] if row else key, ("pending",), days=10):
            if similar(card["text"], ev["text"]) >= 0.6:
                queue.mark(card, "sent")
                queue.refresh_card(card, row)
                stats["sent"] += 1
                return
        if row:
            store.update(row["key"], last_contact=date.today().isoformat())
        return
    # пишет собеседник
    if row:
        cards = _cards_for(row["key"], ("sent", "pending"))
        store.update(row["key"], last_contact=date.today().isoformat(), no_reply_count=0)
        if cards:
            card = cards[0]
            queue.mark(card, "replied")
            queue.refresh_card(card, row)
            stats["replied"] += 1
            buttons = queue.crm_buttons(row["crm_id"]) if row.get("crm_id") and CFG.crm_enabled else None
            with tg.leads():
                tg.send(f"💬 <b>{tg.esc(row.get('name') or key)}</b> ответил(а) на follow-up:\n"
                        f"«{tg.esc(ev['text'][:600])}»", buttons)
        return
    # незнакомый номер — возможно брокер или новый клиент; не чаще раза в день на номер
    k = f"wa_unknown:{key}:{date.today()}"
    if db.kv_get(k):
        return
    db.kv_set(k, 1)
    stats["unknown"] += 1
    who = ev.get("name") or (f"+{key}" if key.isdigit() else "без номера")
    btn = [[{"text": "➕ В список", "callback_data": f"w:add:{key}"}]] if key.isdigit() else None
    tg.send(f"📩 Новый чат в WhatsApp: <b>{tg.esc(who)}</b> {('+' + key) if key.isdigit() else ''}\n"
            f"«{tg.esc(ev['text'][:500])}»", btn)


def add_unknown(key: str) -> dict:
    row = {"key": key, "phone": key, "name": _name(key), "source": "whatsapp", "chat_file": f"{key}.txt",
           "last_contact": date.today().isoformat(), "status": "new"}
    get_store().upsert_many([row])
    return row


# ---------- разбор истории ----------

def import_history(days: int = 365, min_messages: int = 3, limit: int | None = None, workers: int = 3) -> dict:
    """Чаты из истории моста -> Claude извлекает профиль -> список контактов (как /import, но без экспорта)."""
    from concurrent.futures import ThreadPoolExecutor

    from . import importer

    cutoff = (datetime.now() - timedelta(days=days)).timestamp()
    done = db.kv_get("wa_profiled", {}) or {}
    chats = []
    for p in sorted((wa_dir() / "chats").glob("*.jsonl")):
        key = p.stem
        if not key.isdigit():
            continue  # без номера телефона в список не берём
        recs = _load_chat(key)
        if len(recs) < min_messages or recs[-1]["ts"] < cutoff:
            continue
        if not any(r["fromMe"] for r in recs) or all(r["fromMe"] for r in recs):
            continue  # нужен диалог, а не рассылка/спам
        if done.get(key, 0) >= recs[-1]["ts"]:
            continue  # уже разобран и новых сообщений нет
        chats.append((key, recs[-1]["ts"]))
    chats.sort(key=lambda x: x[1], reverse=True)
    if limit:
        chats = chats[:limit]

    def work(item):
        key, ts = item
        chat = to_chat(key)
        try:
            return key, ts, importer._chat_row(chat, importer.extract_profile(chat))
        except Exception as e:
            log.error("profile %s: %s", key, e)
            return key, ts, None

    rows, errors = [], 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for key, ts, row in ex.map(work, chats):
            if row is None:
                errors += 1
                continue
            _render(key)
            rows.append(row)
            done[key] = ts
    added, updated = get_store().upsert_many(rows, overwrite=("last_topic", "sent"))
    db.kv_set("wa_profiled", done)
    return {"chats": len(chats), "added": added, "updated": updated, "errors": errors}


def status(inst: str = "") -> dict:
    _ensure_tables()
    st = db.kv_get(f"wa_status{inst}", {}) or {}
    n = len(list((wa_dir() / "chats").glob("*.jsonl")))
    return {"state": st.get("state", "нет данных"), "code": st.get("code"), "error": st.get("error", ""),
            "qr": st.get("qr"), "browser": st.get("browser", ""), "version": st.get("version", ""),
            "since": datetime.fromtimestamp(st["ts"]).strftime("%Y-%m-%d %H:%M") if st.get("ts") else "",
            "chats": n, "history_done": bool(db.kv_get(f"wa_history_done{inst}"))}


def relink(inst: str = "") -> bool:
    """Сбросить привязку моста и перезапустить его: код привязки придёт в Telegram."""
    import shutil
    import subprocess
    d = wa_dir(inst)
    shutil.rmtree(d / "auth", ignore_errors=True)
    (d / "browser.json").unlink(missing_ok=True)  # вариант подключения подберётся заново
    (d / "relink-requested").write_text("1")  # без этого флага мост сам привязку не запрашивает
    unit = f"followup-wa{inst}"
    r = subprocess.run(["systemctl", "restart", unit], capture_output=True, text=True)
    if r.returncode != 0:
        r = subprocess.run(["sudo", "-n", "systemctl", "restart", unit], capture_output=True, text=True)
    return r.returncode == 0
