"""Email-рассылка агентствам с корпоративной почты (SMTP), малыми партиями и только после «ок» Аиды на каждую партию.

- база: Excel/CSV (например top50_agencies_*.xlsx) -> адреса офисов;
- шаблон письма: тема и текст с {agency}; с незаполненными [скобками] рассылка не стартует;
- раз в день карточка «Партия: N писем» -> «✅ Отправить партию» -> письма уходят по одному с паузами;
- в каждом письме строка отписки; отписавшиеся и ответившие больше не получают писем;
- пароль ящика хранится только в .env на сервере.
"""
from __future__ import annotations

import csv
import io
import logging
import random
import re
import smtplib
import time
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path
from zoneinfo import ZoneInfo

from . import db, tg
from .config import CFG

log = logging.getLogger(__name__)
EMAIL_RX = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
UNSUB = {"en": "If you'd prefer not to hear from me again, just reply \"unsubscribe\" and I won't email you again.",
         "ru": "Если такие письма вам не нужны, ответьте «отписаться» — и я больше не напишу."}
SLOT_HOUR = 10  # карточка партии — после 10:00 по Дубаю, раз в день


def _ensure():
    with db.conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS mail_targets (
            email TEXT PRIMARY KEY, agency TEXT, note TEXT, pos INTEGER,
            status TEXT DEFAULT 'todo',   -- todo / batch / sent / failed / unsub / skip
            batch INTEGER, sent_at TEXT, error TEXT)""")


def settings() -> dict:
    return db.kv_get("mail_settings", {}) or {}


def set_settings(**kw) -> dict:
    s = {**settings(), **{k: v for k, v in kw.items() if v is not None}}
    db.kv_set("mail_settings", s)
    return s


def configured() -> bool:
    return bool(CFG.mail_user and CFG.mail_pass)


# ---------- база ----------

def _rows(path: Path) -> list[list[str]]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
        return [["" if v is None else str(v) for v in row] for row in ws.iter_rows(values_only=True)]
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return list(csv.reader(io.StringIO(text)))


def import_file(path: str | Path) -> dict:
    """Первая строка — заголовки. Берём название агентства и первый email офиса в строке (не личные адреса брокеров)."""
    _ensure()
    rows = [r for r in _rows(Path(path)) if any(c.strip() for c in r)]
    if not rows:
        return {"found": 0, "added": 0}
    head = [h.strip().lower() for h in rows[0]]

    def col(*words, exclude=()):
        for i, h in enumerate(head):
            if any(w in h for w in words) and not any(x in h for x in exclude):
                return i
        return None
    c_name = col("агентств", "agency", "название", "name")
    c_mail = col("email офис", "office email", "email", "почта", exclude=("контакт", "брокер", "broker", "contact"))
    c_note = col("почему", "samana", "сегмент")
    added = found = 0
    with db.conn() as c:
        pos = c.execute("SELECT COALESCE(MAX(pos),0) FROM mail_targets").fetchone()[0]
        for r in rows[1:]:
            cell = r[c_mail] if c_mail is not None and c_mail < len(r) else " ".join(r)
            m = EMAIL_RX.search(cell or "")
            if not m:
                continue
            found += 1
            email = m.group(0).lower()
            name = (r[c_name].strip() if c_name is not None and c_name < len(r) else "") or email.split("@")[1]
            note = r[c_note].strip() if c_note is not None and c_note < len(r) else ""
            pos += 1
            cur = c.execute("INSERT OR IGNORE INTO mail_targets(email, agency, note, pos) VALUES(?,?,?,?)",
                            (email, name, note[:200], pos))
            added += cur.rowcount
    return {"found": found, "added": added, **stats()}


def stats() -> dict:
    _ensure()
    with db.conn() as c:
        return {r["status"]: r["n"] for r in c.execute("SELECT status, count(*) n FROM mail_targets GROUP BY status")}


def unsubscribe(email: str) -> bool:
    _ensure()
    with db.conn() as c:
        cur = c.execute("UPDATE mail_targets SET status='unsub' WHERE email=?", (email.strip().lower(),))
        if not cur.rowcount:
            c.execute("INSERT INTO mail_targets(email, agency, status) VALUES(?,?, 'unsub')", (email.strip().lower(), ""))
    return True


# ---------- письмо ----------

def template() -> dict:
    return db.kv_get("mail_template", {}) or {}


def set_template(subject: str, body: str, lang: str = "en") -> list[str]:
    """Сохраняет шаблон. Возвращает незаполненные [скобки] — с ними рассылка не стартует."""
    db.kv_set("mail_template", {"subject": subject.strip(), "body": body.strip(), "lang": lang})
    return placeholders()


def placeholders() -> list[str]:
    t = template()
    return sorted(set(re.findall(r"\[[^\]\n]{2,80}\]", t.get("subject", "") + "\n" + t.get("body", ""))))


def render(agency: str) -> tuple[str, str]:
    t = template()
    body = t["body"].replace("{agency}", agency).replace("{Agency}", agency)
    body += "\n\n" + UNSUB.get(t.get("lang", "en"), UNSUB["en"])
    return t["subject"].replace("{agency}", agency), body


def ready() -> str:
    """Пустая строка — можно отправлять; иначе чего не хватает."""
    if not configured():
        return "не подключён ящик Samana (адрес и пароль приложения)"
    if not template().get("body"):
        return "нет текста письма"
    if placeholders():
        return "в письме не заполнено: " + ", ".join(placeholders()[:6])
    return ""


def _smtp():
    s = smtplib.SMTP(CFG.mail_host, CFG.mail_port, timeout=60)
    s.starttls()
    s.login(CFG.mail_user, CFG.mail_pass)
    return s


def check_login() -> str:
    try:
        _smtp().quit()
        return ""
    except Exception as e:
        return str(e)[:300]


def send_one(smtp, to: str, agency: str) -> None:
    subject, body = render(agency)
    msg = EmailMessage()
    msg["From"] = formataddr((CFG.mail_from_name or "Aida Suyundikova", CFG.mail_user))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=CFG.mail_user.split("@")[-1])
    msg["List-Unsubscribe"] = f"<mailto:{CFG.mail_user}?subject=unsubscribe>"
    msg.set_content(body)
    smtp.send_message(msg)


def send_test() -> str:
    """Письмо самой себе — посмотреть, как оно придёт."""
    why = ready()
    if why:
        return "Пока не могу: " + why
    s = _smtp()
    send_one(s, CFG.mail_user, "Test Agency")
    s.quit()
    return f"Тестовое письмо отправлено на {CFG.mail_user}"


# ---------- партии ----------

def batch_size() -> int:
    s = settings()
    done = (stats().get("sent", 0) or 0)
    return 5 if done == 0 else int(s.get("daily", 20))  # первая партия — 5 на проверку


def make_batch() -> int | None:
    _ensure()
    n = (db.kv_get("mail_batch_n", 0) or 0) + 1
    with db.conn() as c:
        rows = c.execute("SELECT email FROM mail_targets WHERE status='todo' ORDER BY pos LIMIT ?", (batch_size(),)).fetchall()
        if not rows:
            return None
        c.executemany("UPDATE mail_targets SET status='batch', batch=? WHERE email=?", [(n, r["email"]) for r in rows])
    db.kv_set("mail_batch_n", n)
    return n


def batch_rows(n: int) -> list[dict]:
    with db.conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM mail_targets WHERE batch=? ORDER BY pos", (n,))]


def batch_card(n: int) -> tuple[str, list]:
    rows = batch_rows(n)
    e = tg.esc
    subject, body = render(rows[0]["agency"]) if rows else ("", "")
    todo = [r for r in rows if r["status"] == "batch"]
    sent = [r for r in rows if r["status"] == "sent"]
    failed = [r for r in rows if r["status"] == "failed"]
    lines = [f"📧 <b>Партия {n}: {len(rows)} писем агентствам</b> (с {e(CFG.mail_user)})",
             ", ".join(e(r["agency"]) for r in rows)[:1200], "",
             f"<b>Тема:</b> {e(subject)}", f"<blockquote expandable>{e(body)[:2200]}</blockquote>"]
    if not todo:
        lines.append(f"\n✅ Отправлено {len(sent)}" + (f", не ушло {len(failed)}" if failed else ""))
        return "\n".join(lines), []
    return "\n".join(lines), [[{"text": f"✅ Отправить партию ({len(todo)})", "callback_data": f"ml:send:{n}"}],
                              [{"text": "⏭ Не сегодня", "callback_data": f"ml:skip:{n}"},
                               {"text": "⏸ Пауза рассылки", "callback_data": f"ml:pause:{n}"}]]


def tick(now: datetime | None = None) -> int | None:
    """Раз в день после 10:00 (Дубай, будни), если рассылка запущена и всё готово — карточка новой партии."""
    s = settings()
    if not s.get("active") or ready():
        return None
    now = now or datetime.now(ZoneInfo(CFG.tz))
    if now.hour < SLOT_HOUR or now.weekday() >= 5:
        return None
    day = f"{now:%Y-%m-%d}"
    if db.kv_get("mail_day") == day:
        return None
    db.kv_set("mail_day", day)
    n = make_batch()
    if n is None:
        tg.system("mailout: all targets done")
        return None
    text, btn = batch_card(n)
    msg = tg.send(text, btn)
    db.kv_set(f"mail_card:{n}", msg["message_id"])
    return n


def release(n: int) -> None:
    """«Не сегодня»: вернуть адреса в очередь."""
    with db.conn() as c:
        c.execute("UPDATE mail_targets SET status='todo', batch=NULL WHERE batch=? AND status='batch'", (n,))


def send_batch(n: int, gap=(45, 110), sleep=time.sleep) -> dict:
    """После «✅ Отправить партию»: по одному письму с паузами. Ошибка одного адреса не останавливает остальные."""
    why = ready()
    if why:
        raise RuntimeError(why)
    rows = [r for r in batch_rows(n) if r["status"] == "batch"]
    ok = bad = 0
    smtp = _smtp()
    try:
        for i, r in enumerate(rows):
            try:
                send_one(smtp, r["email"], r["agency"])
                st, err = "sent", ""
                ok += 1
            except smtplib.SMTPServerDisconnected:
                smtp = _smtp()
                send_one(smtp, r["email"], r["agency"])
                st, err = "sent", ""
                ok += 1
            except Exception as ex:
                st, err = "failed", str(ex)[:200]
                bad += 1
            with db.conn() as c:
                c.execute("UPDATE mail_targets SET status=?, error=?, sent_at=datetime('now','localtime') WHERE email=?",
                          (st, err, r["email"]))
            if i < len(rows) - 1:
                sleep(random.uniform(*gap))
    finally:
        try:
            smtp.quit()
        except Exception:
            pass
    mid = db.kv_get(f"mail_card:{n}")
    if mid:
        text, btn = batch_card(n)
        tg.edit(mid, text, btn)
    tg.system(f"mailout batch {n}: sent {ok}, failed {bad}")
    return {"sent": ok, "failed": bad}
