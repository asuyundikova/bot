"""Telegram-бот follow-up: приём экспортов, проверка списка, карточки очереди и отметки."""
from __future__ import annotations

import logging
import re
import threading
import time
import traceback
from collections import Counter
from datetime import date

from . import db, importer, news, queue, rules, tg
from .config import CFG
from .store import get_store

log = logging.getLogger("fu.bot")

HELP = """<b>Follow-up</b>
Можно без команд: просто напиши или скажи голосом, что нужно — «собери новости», «что по Ахмеду?»,
«прогони все задачи», «подними новый сервис». Команды ниже — запасной вариант.

Пришли сюда экспорт чатов WhatsApp (.zip или .txt, без медиа) — можно пачкой.

/import — разобрать присланные чаты и подтянуть лиды из таблицы
/review — проверить список: ⭐ перспективный / ✅ оставить / 🗑 убрать
/queue — собрать очередь сейчас (обычно сама по понедельникам)
/news — собрать новости сейчас (обычно сами каждое утро)
/sources — проверить, открываются ли каналы и сайты
/crm — подтянуть лиды из CRM (обычно само перед очередью)
/wa — состояние WhatsApp-моста · /wa_import — разобрать историю чатов · /wa_relink — привязать заново
/ask телефон или имя — помощник: разбор запроса, варианты, готовый ответ
/stats — сводка
/find имя или телефон — карточка человека
/note телефон текст — добавить заметку"""

# что ждём от Аиды следующим сообщением: ("edit"|"reply_note"|"regen", card_id)
pending_input: dict[int, tuple] = {}
_SHEET_RX = re.compile(r"https://docs\.google\.com/spreadsheets/d/[\w-]{20,}[^\s]*")
review_list: list[str] = []
busy = threading.Lock()


def run_bg(title: str, fn, done):
    """Долгие операции (LLM) — в фоне, чтобы бот продолжал принимать кнопки."""
    if not busy.acquire(blocking=False):
        tg.send("⏳ Уже идёт другая операция, подожди пару минут.")
        return

    def worker():
        try:
            try:
                tg.api("sendChatAction", chat_id=CFG.tg_owner_id, action="typing")  # без лишних сообщений
            except Exception:
                pass
            done(fn())
        except Exception as e:
            log.exception(title)
            tg.send(f"❌ {tg.esc(title)}: {tg.esc(str(e))[:1500]}")
        finally:
            busy.release()

    tg.spawn(worker)


# ---------- команды ----------

def cmd_import(_args):
    def job():
        res = {"chats": importer.import_inbox()}
        try:
            res["leads"] = importer.import_leads()
        except Exception as e:
            res["leads"] = {"error": str(e)}
        return res

    def done(res):
        c, l = res["chats"], res["leads"]
        lines = [f"✅ Чаты: файлов {c.get('files', 0)}, чатов {c.get('chats', 0)}, "
                 f"новых {c.get('added', 0)}, обновлено {c.get('updated', 0)}, ошибок {c.get('errors', 0)}"]
        if c.get("my_name"):
            lines.append(f"Твои сообщения в экспорте подписаны как: <b>{tg.esc(c['my_name'])}</b> "
                         "(если не так — впиши FU_MY_NAMES в .env)")
        if "error" in l:
            lines.append(f"⚠️ Лиды: {tg.esc(l['error'])[:300]}")
        elif "skipped" in l:
            lines.append(f"Лиды: {tg.esc(l['skipped'])}")
        else:
            lines.append(f"Лиды: в таблице {l['leads']}, новых {l['added']}, обновлено {l['updated']}")
        lines.append("Дальше — /review, чтобы проверить список.")
        tg.send("\n".join(lines))

    run_bg("Разбираю переписки (минута на ~5 чатов)", job, done)


def _review_card(i: int) -> tuple[str, list]:
    row = get_store().get(review_list[i])
    if not row:
        return "Контакт уже не найден", []
    role = {"client": "клиент", "broker": "брокер"}.get(row.get("role"), row.get("role") or "?")
    txt = (f"<b>{tg.esc(row.get('name') or row['key'])}</b> · {tg.esc(role)} · "
           f"{('+' + tg.esc(row['phone'])) if row.get('phone') else '<i>нет телефона</i>'}\n"
           f"Запрос: {tg.esc(row.get('interest'))}\n"
           f"Район/тип/бюджет: {tg.esc(row.get('area'))} / {tg.esc(row.get('property_type'))} / {tg.esc(row.get('budget'))}\n"
           f"Отправляли: {tg.esc(row.get('sent'))}\n"
           f"Остановились: {tg.esc(row.get('last_topic'))}\n"
           f"Последний контакт: {tg.esc(row.get('last_contact'))} · приоритет от агента: {tg.esc(row.get('priority'))}\n"
           f"<i>{i + 1} из {len(review_list)}</i>")
    btn = [[{"text": "⭐ Перспективный", "callback_data": f"r:hot:{i}"},
            {"text": "✅ Оставить", "callback_data": f"r:ok:{i}"}],
           [{"text": "🗑 Убрать", "callback_data": f"r:drop:{i}"},
            {"text": "⏭ Потом", "callback_data": f"r:later:{i}"}]]
    return txt, btn


def cmd_review(_args):
    global review_list
    rows = [r for r in get_store().all()
            if not (r.get("checked") or "").strip() and r.get("status") not in ("excluded", "do_not_contact", "closed")]
    rows.sort(key=lambda r: (r.get("priority") or "2", r.get("last_contact") or ""), reverse=False)
    review_list = [r["key"] for r in rows]
    if not review_list:
        tg.send("Всё проверено 👍")
        return
    tg.send(f"На проверку: {len(review_list)}. Без телефона в очередь не попадут — впиши номер в таблицу.")
    txt, btn = _review_card(0)
    tg.send(txt, btn)


def cmd_queue(args):
    limit = int(args[0]) if args and args[0].isdigit() else None
    run_bg("Собираю очередь и пишу тексты", lambda: queue.build(limit),
           lambda r: tg.send(f"Готово: карточек {r['cards']}" + (f", ошибок {len(r['errors'])}" if r["errors"] else "")))


def cmd_news(_args):
    if not news.load_sources():
        tg.send("Источники не заданы: sources.txt или FU_NEWS_CHANNELS в .env.")
        return
    run_bg("Собираю новости", news.collect,
           lambda r: tg.send(f"📰 Новых постов {r['fetched']}, полезных {r['relevant']}"
                             + (f"\n⚠️ {tg.esc('; '.join(r['errors']))}" if r["errors"] else "")))


def cmd_sources(_args):
    def done(res):
        lines = [("✅" if r["ok"] else "❌") + f" {tg.esc(r['source'])} ({r['kind']}, {r['items']}): {tg.esc(r['newest'])}"
                 for r in res]
        tg.send("Источники новостей:\n" + "\n".join(lines)[:3800])
    run_bg("Проверяю источники", news.check_sources, done)


def cmd_crm(_args):
    if not CFG.crm_enabled:
        tg.send("CRM выключена: FU_CRM_ENABLED=1 в .env")
        return
    from . import crm
    run_bg("Обновляю список из CRM", crm.sync,
           lambda r: tg.send(f"CRM → список: живых {r['live']}, свежих New Lead {r['new_fresh']}, "
                             f"новых в списке {r['added']}, обновлено {r['updated']}"))


def cmd_wa(_args):
    from . import wa_live
    st = wa_live.status()
    icon = "✅" if st["state"] == "open" else "⚠️"
    tg.send(f"{icon} WhatsApp-мост: {tg.esc(str(st['state']))} {tg.esc(str(st['code'] or ''))} с {tg.esc(st['since'])}\n"
            f"Чатов получено: {st['chats']} · история {'загружена' if st['history_done'] else 'ещё идёт / не начиналась'}\n"
            "Мост только читает: в WhatsApp ничего не отправляет.")


def cmd_wa_import(args):
    from . import wa_live
    limit = int(args[0]) if args and args[0].isdigit() else None
    run_bg("Разбираю историю WhatsApp (≈ минута на 5 чатов)",
           lambda: wa_live.import_history(days=CFG.wa_history_days, limit=limit),
           lambda r: tg.send(f"✅ История: чатов {r['chats']}, новых в списке {r['added']}, обновлено {r['updated']}, "
                             f"ошибок {r['errors']}.\nДальше — /review"))


def cmd_wa_relink(args):
    """/wa_relink — основной номер; /wa_relink 2 — второй."""
    from . import wa_live
    inst = "2" if args and args[0].strip() == "2" else ""
    ok = wa_live.relink(inst)
    tg.send("🔗 Привязка сброшена, мост перезапущен — сейчас придёт код." if ok else
            "Привязку сбросила, но перезапустить мост не смогла — напиши Claude «проверь сервер».")


def cmd_ask(args):
    """/ask телефон|имя [указание] — разобрать чат сейчас."""
    from . import copilot
    from .phones import normalize
    if not args:
        tg.send("/ask телефон или имя [что учесть] — разберу переписку и подготовлю ответ")
        return
    store = get_store()
    key = normalize(args[0], CFG.default_country_code)
    if not key:
        hit = next((r for r in store.all() if args[0].lower() in (r.get("name") or "").lower() and r.get("phone")), None)
        key = hit["phone"] if hit else ""
    if not key:
        tg.send("Не нашла такой контакт")
        return
    tg.send("🧠 Разбираю переписку и ищу варианты… (1–3 минуты)")
    copilot.start_bg(key, "reply", " ".join(args[1:]))


def cmd_stats(_args):
    rows = get_store().all()
    st = Counter(r.get("status") or "new" for r in rows)
    roles = Counter(r.get("role") or "?" for r in rows)
    checked = sum(1 for r in rows if (r.get("checked") or "").lower() in ("yes", "да"))
    eligible = len([r for r in rows if not rules.why_not(r)])
    with db.conn() as c:
        cards = Counter(r["status"] for r in c.execute(
            "SELECT status FROM cards WHERE created_at >= date('now','-7 day')"))
        nnews = c.execute("SELECT count(*) FROM news WHERE relevant=1").fetchone()[0]
    tg.send(f"👥 Всего {len(rows)} · клиенты {roles.get('client', 0)} · брокеры {roles.get('broker', 0)}\n"
            f"Проверено {checked} · можно писать сейчас {eligible}\n"
            f"Статусы: {tg.esc(', '.join(f'{k} {v}' for k, v in st.most_common()))}\n"
            f"За 7 дней: отправлено {cards.get('sent', 0) + cards.get('replied', 0)}, "
            f"ответили {cards.get('replied', 0)}, ждут {cards.get('pending', 0)}\n"
            f"📰 Новостей в базе: {nnews}")


def cmd_find(args):
    q = " ".join(args).lower().strip()
    if not q:
        tg.send("/find имя или телефон")
        return
    hits = [r for r in get_store().all() if q in (r.get("name") or "").lower() or q.lstrip("+") in r.get("phone", "")]
    if not hits:
        tg.send("Не нашла")
        return
    for r in hits[:5]:
        tg.send(f"<b>{tg.esc(r.get('name'))}</b> +{tg.esc(r.get('phone'))} · {tg.esc(r.get('role'))} · {tg.esc(r.get('status'))}\n"
                f"Запрос: {tg.esc(r.get('interest'))}\nОстановились: {tg.esc(r.get('last_topic'))}\n"
                f"Последний контакт: {tg.esc(r.get('last_contact'))} · follow-up: {tg.esc(r.get('last_followup'))}\n"
                f"Почему не в очереди: {tg.esc(rules.why_not(r) or 'может попасть')}")


def cmd_note(args):
    if len(args) < 2:
        tg.send("/note телефон текст")
        return
    store = get_store()
    from .phones import normalize
    key = normalize(args[0], CFG.default_country_code) or args[0]
    row = store.get(key)
    if not row:
        tg.send("Не нашла такой номер")
        return
    note = " ".join(args[1:])
    store.update(key, notes=((row.get("notes") + " | ") if row.get("notes") else "") + f"{date.today()}: {note}")
    tg.send("📝 Записала")


COMMANDS = {"/import": cmd_import, "/review": cmd_review, "/queue": cmd_queue, "/news": cmd_news,
            "/stats": cmd_stats, "/sources": cmd_sources, "/crm": cmd_crm,
            "/wa": cmd_wa, "/ask": cmd_ask, "/wa_import": cmd_wa_import, "/wa_relink": cmd_wa_relink, "/find": cmd_find, "/note": cmd_note}


# ---------- обработка апдейтов ----------

def on_document(msg):
    doc = msg["document"]
    name = doc.get("file_name") or "chat.txt"
    low = name.lower()
    is_chat_export = low.endswith(".zip") or (low.endswith(".txt") and "whatsapp" in low)
    if not is_chat_export:  # любой другой файл — ассистенту: он сам поймёт, что это (например, список админов групп)
        if doc.get("file_size", 0) > 20 * 1024 * 1024:
            tg.send("Файл больше 20 МБ — Telegram не даёт боту скачать такой.")
            return
        files = CFG.data_dir / "files"
        files.mkdir(parents=True, exist_ok=True)
        dest = files / f"{int(time.time())}-{name.replace('/', '_')}"
        tg.download(doc["file_id"], dest)
        if low.endswith(".vcf") and re.search(r"таблиц|excel|эксел|обзвон|звон", msg.get("caption") or "", re.I):
            from . import callsheet  # телефонная книга -> таблица для обзвона, без ассистента
            tg.spawn(callsheet.send, dest)
            return
        from . import agencies
        if agencies.is_agencies_file(dest):  # список агентств с представителями — грузим сразу, без ассистента
            tg.send(agencies.summary_text(agencies.import_file(dest)))
            return
        from . import assistant
        assistant.handle(f"Аида прислала файл {dest} (имя «{name}»). Подпись: «{msg.get('caption') or ''}». "
                         "Посмотри, что это, и сделай, что она просит; если не сказала — коротко скажи, что в файле, "
                         "и предложи действие.")
        return
    if doc.get("file_size", 0) > 20 * 1024 * 1024:
        tg.send("Файл больше 20 МБ — экспортируй без медиа.")
        return
    CFG.ensure_dirs()
    dest = CFG.inbox_dir / f"{int(time.time() * 1000)}-{name.replace('/', '_')}"
    tg.download(doc["file_id"], dest)
    n = len([p for p in CFG.inbox_dir.iterdir() if p.is_file()])
    tg.send(f"📥 {tg.esc(name)} — в очереди на разбор: {n}. Когда пришлёшь все — /import")


def on_voice(msg):
    """Голосовое -> расшифровка на сервере -> как обычный текст (в том числе ответ на «пришли свой текст»)."""
    v = msg.get("voice") or msg.get("audio")
    CFG.ensure_dirs()
    path = CFG.data_dir / "voice" / f"{v['file_unique_id']}.ogg"
    path.parent.mkdir(exist_ok=True)

    def work():
        from . import assistant
        tg.download(v["file_id"], path)
        text = assistant.transcribe(path)
        path.unlink(missing_ok=True)
        if not text:
            raise RuntimeError("не разобрала слова, повтори, пожалуйста")
        tg.send(f"🎙 <i>{tg.esc(text)}</i>")
        on_text({**msg, "text": text})
        return None
    tg.spawn(_safe, work)


def _safe(fn):
    try:
        fn()
    except Exception as e:
        log.exception("voice")
        tg.send(f"❌ Голосовое: {tg.esc(str(e))[:300]}")


_TOKEN_RX = re.compile(r"\b(\d{8,11}:[A-Za-z0-9_-]{35})\b")


def connect_leads_bot(token: str, msg: dict) -> None:
    """Токен второго бота, присланный Аидой в чат: проверяем, сохраняем в .env на сервере, стираем из чата.
    В ИИ и в GitHub токен не попадает."""
    import requests

    from .config import ROOT
    try:
        tg.api("deleteMessage", chat_id=msg["chat"]["id"], message_id=msg["message_id"])
    except Exception:
        pass
    me = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=30).json()
    if not me.get("ok"):
        tg.send("Этот токен Telegram не принял. Проверь его в @BotFather (/mybots → API Token) и пришли ещё раз.")
        return
    if token == CFG.tg_token:
        tg.send("Это токен этого же бота — нужен токен бота Aida Leads.")
        return
    env = ROOT / ".env"
    lines = [l for l in (env.read_text(encoding="utf-8").splitlines() if env.exists() else [])
             if not l.startswith("FU_TG_LEADS_TOKEN=")]
    env.write_text("\n".join(lines + [f"FU_TG_LEADS_TOKEN={token}"]) + "\n", encoding="utf-8")
    env.chmod(0o600)
    CFG.tg_leads_token = token
    name = "@" + me["result"].get("username", "")
    try:
        with tg.leads():
            tg.send("✅ Aida Leads подключён. Сюда будут приходить карточки клиентов: новые лиды, ответы клиентов "
                    "с разбором, follow-up и письма.")
        tg.send(f"✅ Бот {tg.esc(name)} подключён, сообщение с токеном я стёрла. Карточки клиентов теперь идут туда.")
    except Exception:
        tg.send(f"Токен сохранён, но написать в {tg.esc(name)} я пока не могу: открой этого бота и нажми "
                "<b>Start</b> — после этого карточки клиентов пойдут туда.")
    start_leads_bot()


_MAILBOX_RX = re.compile(r"^(?:почта|ящик|mail)\s*:?\s*([\w.+-]+@[\w.-]+\.[a-z]{2,})\s+(\S+)(?:\s+([\w.-]+\.[a-z]{2,}))?\s*$",
                         re.I)


def connect_mailbox(m, msg: dict) -> None:
    """«почта адрес пароль [сервер]» — сохраняет ящик для рассылки в .env, стирает сообщение, проверяет вход.
    В ИИ и в GitHub пароль не попадает."""
    from . import mailout
    from .config import ROOT
    try:
        tg.api("deleteMessage", chat_id=msg["chat"]["id"], message_id=msg["message_id"])
    except Exception:
        pass
    vals = {"FU_MAIL_USER": m.group(1), "FU_MAIL_PASS": m.group(2)}
    if m.group(3):
        vals["FU_MAIL_HOST"] = m.group(3)
    env = ROOT / ".env"
    lines = [l for l in (env.read_text(encoding="utf-8").splitlines() if env.exists() else [])
             if l.split("=", 1)[0] not in vals]
    env.write_text("\n".join(lines + [f"{k}={v}" for k, v in vals.items()]) + "\n", encoding="utf-8")
    env.chmod(0o600)
    CFG.mail_user, CFG.mail_pass = vals["FU_MAIL_USER"], vals["FU_MAIL_PASS"]
    CFG.mail_host = vals.get("FU_MAIL_HOST", CFG.mail_host)
    err = mailout.check_login()
    if err:
        tg.send(f"Ящик {tg.esc(CFG.mail_user)} сохранила (сообщение с паролем стёрла), но войти не получилось: "
                f"<i>{tg.esc(err)}</i>\nСкорее всего, нужен «пароль приложения» или IT Samana должны разрешить "
                "отправку программой (SMTP). Перешли им этот текст ошибки.")
    else:
        tg.send(f"✅ Ящик {tg.esc(CFG.mail_user)} подключён, сообщение с паролем стёрла. "
                "Скажи «пришли тестовое письмо» — отправлю письмо тебе самой.")


def on_text(msg):
    text = (msg.get("text") or "").strip()
    chat_id = msg["chat"]["id"]
    mb = _MAILBOX_RX.match(text)
    if mb:  # пароль ящика — обрабатывает код, ассистенту (ИИ) не передаём
        connect_mailbox(mb, msg)
        return
    m = _TOKEN_RX.search(text)
    if m:  # токен бота — обрабатывает код, ассистенту (ИИ) не передаём
        connect_leads_bot(m.group(1), msg)
        return
    if _SHEET_RX.search(text) and re.search(r"агентств|agenc", text, re.I) and not re.search(r"справочник", text, re.I):
        # список агентств по ссылке на Google Таблицу — грузит код, ассистенту (ИИ) не передаём
        def load():
            from . import agencies
            tg.send("🏢 Загружаю список агентств, это около минуты…")
            try:
                tg.send(agencies.summary_text(agencies.import_file(_SHEET_RX.search(text).group(0))))
            except Exception as e:
                tg.send(f"Список агентств не загрузился: {tg.esc(str(e)[:300])}")
        tg.spawn(load)
        return
    if text.startswith("/"):
        parts = text.split()
        cmd = parts[0].split("@")[0].lower()
        pending_input.pop(chat_id, None)
        if cmd in ("/start", "/help"):
            tg.send(HELP)
        elif cmd in COMMANDS:
            COMMANDS[cmd](parts[1:])
        else:
            tg.send(HELP)
        return
    waiting = pending_input.pop(chat_id, None)
    if not waiting:
        from . import approve_mcp, assistant, coach
        if coach.on_text(text):  # ответ на вопрос урока, реплика тренировки или итог дня
            return
        wait = approve_mcp.pending()
        if wait:  # ассистент ждёт кнопку — объясняем сразу, сообщение не теряем
            tg.send("⏸ Сейчас я жду твоего ответа на вопрос выше: <b>" + tg.esc(wait.get("what") or "разрешение")
                    + "</b>. Нажми «Да» или «Не надо» под ним — и сразу займусь этим сообщением.")
        assistant.handle(text)  # без команд: обычная просьба -> ассистент на сервере
        return
    kind, cid = waiting[0], waiting[1]
    card = queue.get_card(cid) if kind in ("edit", "regen", "reply_note") else {"key": ""}
    if not card:
        return
    row = get_store().get(card["key"]) if card.get("key") else None
    if kind == "edit":
        card["text"] = text
        card["reason"] = (card.get("reason") or "") + " · текст Аиды"
        queue.save_card(card)
        queue.post_card(card, row)  # новая карточка с новой ссылкой
    elif kind == "regen":
        def job():
            res = queue.write_message(row, [card["text"]], instruction="" if text == "-" else text)
            card.update(text=res["text"], news_id=res.get("news_id", ""), reason=res.get("reason", ""))
            queue.save_card(card)
            queue.post_card(card, row)
            return None
        run_bg("Переписываю", job, lambda _r: None)
    elif kind == "rg_fail":
        from . import regroup
        regroup.fail(waiting[2], text)
    elif kind == "ar_edit":
        from . import agent_req
        agent_req._set(waiting[2], reply=text, tg_message_id=None)
        agent_req.post(waiting[2])
    elif kind == "em_redo":
        from . import email_draft
        e = email_draft.get(waiting[2])
        instr = "" if text == "-" else text
        run_bg("Переписываю письма", lambda: email_draft.show_menu(email_draft.draft(e["lead_id"], instr)),
               lambda _r: None)
    elif kind in ("cp_edit", "cp_more", "cp_alt"):
        from . import copilot
        d = copilot.get(waiting[2])
        if not d:
            return
        if kind == "cp_edit":
            d["reply"] = text
            d["status"] = "draft"
            copilot.save(d)
            copilot.post(d)  # новая карточка с новой ссылкой и кнопкой отправки
        else:
            tg.send("🧠 Думаю…")
            copilot.start_bg(d["key"], "more" if kind == "cp_more" else "reply", "" if text == "-" else text)
    elif kind == "crm_note":
        from . import crm
        lead_id = waiting[2]
        if text == "-":
            tg.send("Ок, без заметки")
            return
        run_bg("Пишу заметку в CRM", lambda: crm.add_note(lead_id, text),
               lambda _r: tg.send("📝 Заметка в CRM записана"))
    elif kind == "reply_note":
        if text != "-":
            get_store().update(card["key"], last_topic=f"{date.today()}: {text}")
            get_store().log(card["key"], card["name"], "что ответил", text)
        tg.send("Записала ✍️")


def on_callback(cq):
    data = cq.get("data", "")
    try:  # бот был занят дольше 15 с — Telegram уже не принимает ответ, но нажатие всё равно обрабатываем
        tg.api("answerCallbackQuery", callback_query_id=cq["id"])
    except Exception:
        pass
    chat_id = cq["message"]["chat"]["id"]
    kind, action, ident = (data.split(":", 2) + ["", "", ""])[:3]
    if kind == "c":
        card = queue.get_card(int(ident))
        if not card:
            return
        row = get_store().get(card["key"])
        if action in ("sent", "replied", "stop", "skip"):
            queue.mark(card, action)
            queue.refresh_card(card, row)
            if action == "replied":
                pending_input[chat_id] = ("reply_note", card["id"])
                tg.send(f"Что ответил(а) {tg.esc(card['name'])}? Коротко одной строкой (или «-»).")
        elif action == "edit":
            pending_input[chat_id] = ("edit", card["id"])
            tg.send("Пришли свой текст целиком — сделаю новую ссылку.")
        elif action == "regen":
            pending_input[chat_id] = ("regen", card["id"])
            tg.send("Что поменять? Например: «короче», «на вы», «без новости, спроси про бюджет». Или «-».")
    elif data.startswith("n:"):
        pending_input[chat_id] = ("crm_note", 0, data[2:])
        tg.send("Текст заметки для CRM одним сообщением (или «-»).")
    elif kind == "s":
        from . import crm
        status = crm.STATUS_CODES.get(action)
        if not status:
            return
        lead_id = ident
        run_bg(f"Ставлю в CRM статус {status}", lambda: crm.set_status(lead_id, status),
               lambda r: tg.send(f"✅ CRM: статус <b>{tg.esc(status)}</b>"
                                 + (f" (был {tg.esc(str(r.get('previous_status') or r.get('previous') or ''))})"
                                    if isinstance(r, dict) and (r.get('previous_status') or r.get('previous')) else "")))
        if status in crm.TO_LOCAL_STATUS:
            store = get_store()
            hit = next((r for r in store.all() if r.get("crm_id") == lead_id), None)
            if hit:
                store.update(hit["key"], status=crm.TO_LOCAL_STATUS[status], crm_status=status)
    elif data.startswith("src:"):
        from . import assistant
        tg.send(assistant.sources_text(int(data[4:])))
    elif kind == "rw":
        from . import assistant
        assistant.rewrite(action, int(ident))
    elif kind == "p":
        from . import approve_mcp
        res = approve_mcp.answer(int(ident), action)
        try:  # вопрос после ответа убираем из чата, чтобы не копились
            tg.api("deleteMessage", chat_id=chat_id, message_id=cq["message"]["message_id"])
        except Exception:
            try:
                tg.api("editMessageReplyMarkup", chat_id=chat_id, message_id=cq["message"]["message_id"],
                       reply_markup={"inline_keyboard": []})
            except Exception:
                pass
        if action != "yes":  # «да» — без лишней строки; отказ и «30 минут не спрашивать» подтверждаем
            tg.send(res)
    elif kind == "a":
        from . import assistant
        n = int(ident)
        if action == "yes":
            run_bg("Пишу в CRM", lambda: assistant.confirm(n), lambda r: tg.send(r))
        else:
            tg.send("Ок, не записываю")
    elif data.startswith("e:"):  # письмо лиду (нет WhatsApp)
        from . import email_draft
        lead_id = data[2:]

        def mk():
            email_draft.show_menu(email_draft.draft(lead_id))
        tg.send("📧 Готовлю три варианта письма по запросу лида, подбираю проекты и фото… (2–4 минуты)")
        run_bg("Письмо лиду", mk, lambda _r: None)
    elif kind == "em":
        from . import email_draft
        eid = int(ident)
        if action == "open":
            email_draft.show(eid)
        elif action == "send":
            run_bg("Показываю, как письмо уйдёт", lambda: email_draft.confirm(eid), lambda _r: None)
        elif action == "yes":
            run_bg("Отправляю письмо", lambda: email_draft.send(eid), lambda r: tg.send(tg.esc(r)))
        elif action == "no":
            tg.send("Ок, не отправляю. Черновик остался выше.")
        elif action in ("edit", "regen"):
            pending_input[chat_id] = ("em_redo", 0, eid)
            tg.send("Что поменять в письме? (короче, другой тон, другие проекты, на русском…) Или «-» — просто другой вариант.")
    elif kind == "rm":
        from . import assistant, reminders
        prompt = reminders.act(int(ident), action)
        if prompt:
            assistant.handle(prompt)
    elif kind == "ml":  # рассылка агентствам: партия
        from . import mailout
        n = int(ident)
        if action == "send":
            run_bg("Отправляю партию писем", lambda: mailout.send_batch(n),
                   lambda r: tg.send(f"📧 Партия {n}: отправлено {r['sent']}"
                                     + (f", не ушло {r['failed']}" if r["failed"] else "")))
        elif action in ("skip", "pause"):
            mailout.release(n)
            if action == "pause":
                mailout.set_settings(active=False)
            tg.send("Ок, сегодня не отправляю." if action == "skip" else "⏸ Рассылка на паузе. Скажи «продолжи рассылку».")
    elif kind == "q":  # запрос агента: материалы
        from . import agent_req
        rid = int(ident)
        if action == "send":
            agent_req.approve(rid)
        elif action == "skip":
            agent_req._set(rid, status="skipped")
            agent_req.refresh(rid)
        elif action == "edit":
            pending_input[chat_id] = ("ar_edit", 0, rid)
            tg.send("Пришли свой текст для агента — файлы останутся те же.")
    elif kind == "co":
        from . import coach
        coach.callback(action)
    elif kind == "ag":
        from . import agencies
        a = agencies.get(ident)
        if a:
            text, buttons = agencies.card(a)
            tg.send(text, buttons)
    elif kind == "g":
        from . import regroup
        key = regroup._key_from_cb(ident)
        t = regroup.get(key)
        if not t:
            return
        if action == "send":
            text, _ = regroup.card(t)
            tg.edit(cq["message"]["message_id"], text + f"\n\n❓ <b>Отправить этот текст на +{tg.esc(t['phone'])}?</b>",
                    [[{"text": "Да, отправить", "callback_data": f"g:yes:{key}"[:64]},
                      {"text": "Отмена", "callback_data": f"g:no:{key}"[:64]}]])
        elif action == "yes":
            regroup.queue_send(key)
        elif action == "no":  # отмена / вернуть в работу: туда, где карточка была
            regroup.update(key, status="sent" if t.get("sent_at") else "card")
        elif action == "fail":
            regroup.update(key, status="failing")
        elif action in regroup.FAIL:
            regroup.fail(key, regroup.FAIL[action])
        elif action == "fother":
            pending_input[chat_id] = ("rg_fail", 0, key)
            tg.send("Напиши коротко, почему не получилось — запишу в карточку.")
        elif action == "done":
            regroup.update(key, status="sent", sent_at=time.strftime("%Y-%m-%d %H:%M"))
        elif action == "skip":
            regroup.update(key, status="skipped")
        elif action == "del":
            regroup.update(key, status="removed")
        elif action == "next":
            run_bg("Ищу другого человека в агентстве", lambda: regroup.next_person(key), lambda _r: None)
    elif kind == "mu":
        from . import muse
        msg = cq["message"]
        body = msg.get("text", "")
        if action == "send":
            why = muse.send(ident)
            tg.edit(msg["message_id"], tg.esc(body) + ("\n\n✋ Не отправила: " + tg.esc(why) if why else
                                                       "\n\n✅ Отправлено Muse на твой WhatsApp"))
        else:
            tg.edit(msg["message_id"], tg.esc(body) + "\n\n✖️ Отменено")
    elif kind == "x":
        from . import copilot
        d = copilot.get(int(ident))
        if not d:
            return
        msg_id = cq["message"]["message_id"]
        if action == "send":
            tg.edit(msg_id, copilot.card_text(d) + f"\n\n❓ <b>Отправить этот текст на +{tg.esc(d['phone'])}?</b>",
                    copilot.confirm_buttons(d["id"]))
        elif action == "yes":
            try:
                copilot.queue_send(d)
                copilot.refresh(d)
            except Exception as e:
                tg.send(f"❌ {tg.esc(str(e))}")
        elif action == "no":
            copilot.refresh(d)
        elif action == "edit":
            pending_input[chat_id] = ("cp_edit", 0, d["id"])
            tg.send("Пришли свой текст целиком — сделаю новую карточку с кнопкой отправки.")
        elif action == "alt":
            d["reply"] = d["res"].get("reply_alt") or d["reply"]
            copilot.save(d)
            copilot.refresh(d)
        elif action == "more":
            pending_input[chat_id] = ("cp_more", 0, d["id"])
            tg.send("Что учесть в новых вариантах? (бюджет выше, другой район, готовое жильё…) Или «-».")
        elif action == "note":
            from . import crm
            row = get_store().get(d["key"]) or {}
            note = d["res"].get("crm_note", "")
            if row.get("crm_id") and note:
                lead_id = row["crm_id"]
                run_bg("Пишу разбор в CRM", lambda: crm.add_note(lead_id, note),
                       lambda _r: tg.send("📝 Разбор записан в CRM"))
    elif kind == "f":
        from . import copilot, crm
        lead_id = data[2:]

        def first():
            lead = crm.get_lead(lead_id)
            from .phones import normalize
            phone = normalize(lead.get("phone"), CFG.default_country_code)
            if not phone:
                raise RuntimeError("у лида нет телефона")
            copilot.run_and_post(phone, "first", lead=lead)
        tg.send("✍️ Готовлю первое сообщение…")
        run_bg("Первое сообщение лиду", first, lambda _r: None)
    elif kind == "w" and action == "add":
        from . import wa_live
        row = wa_live.add_unknown(ident)
        tg.send(f"➕ Добавила в список: {tg.esc(row.get('name') or ident)}. Профиль заполнится при /wa_import, "
                "проверить — /review.")
    elif kind == "r":
        i = int(ident)
        if i >= len(review_list):
            tg.send("Список устарел — /review")
            return
        key = review_list[i]
        store = get_store()
        if action == "hot":
            store.update(key, checked="yes", priority="1", status="active")
        elif action == "ok":
            row = store.get(key) or {}
            store.update(key, checked="yes", status="active" if row.get("status") in ("", "new") else row.get("status"))
        elif action == "drop":
            store.update(key, checked="no", status="excluded")
        label = {"hot": "⭐ перспективный", "ok": "✅ оставлен", "drop": "🗑 убран", "later": "⏭ потом"}[action]
        tg.edit(cq["message"]["message_id"], cq["message"].get("text", "")[:3500] + f"\n\n{label}")
        if i + 1 < len(review_list):
            txt, btn = _review_card(i + 1)
            tg.send(txt, btn)
        else:
            tg.send("Проверка закончена. /queue — собрать первую очередь.")


def handle(update):
    msg = update.get("message")
    cq = update.get("callback_query")
    user = (msg or cq or {}).get("from", {})
    if CFG.tg_owner_id == 0:
        if msg:
            tg.send(f"Твой Telegram id: <code>{user.get('id')}</code>. Впиши его в .env как FU_TG_OWNER_ID и перезапусти.",
                    chat_id=msg["chat"]["id"])
        return
    if user.get("id") != CFG.tg_owner_id:
        return  # чужих молча игнорируем
    if msg and msg.get("message_id"):
        db.kv_set("last_owner_message_id", msg["message_id"])  # для «очисти чат»
    if cq:
        on_callback(cq)
    elif msg and (msg.get("voice") or msg.get("audio")):
        on_voice(msg)
    elif msg and msg.get("document"):
        on_document(msg)
    elif msg and msg.get("text"):
        on_text(msg)


def wa_loop():
    """Каждые 20 секунд забирает события WhatsApp-моста: авто-отметки, входящие, история, разборы помощника."""
    from . import copilot, wa_live
    while True:
        try:
            wa_live.ingest()
            copilot.tick()
            from . import mailout, regroup, reminders
            regroup.tick()
            reminders.tick()
            mailout.tick()
            from . import coach
            coach.tick()
            from . import daily_post
            daily_post.tick()
        except Exception:
            log.error("wa ingest: %s", traceback.format_exc())
        time.sleep(20)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not CFG.tg_token:
        raise SystemExit("FU_TG_TOKEN не задан в .env")
    tg.api("setMyCommands", commands=[
        {"command": c.strip("/"), "description": d} for c, d in [
            ("/review", "проверить список"), ("/queue", "собрать очередь"), ("/import", "разобрать чаты и лиды"),
            ("/news", "собрать новости"), ("/wa", "WhatsApp-мост"), ("/wa_import", "разобрать историю WhatsApp"),
            ("/crm", "лиды из CRM"), ("/ask", "помощник по чату"), ("/stats", "сводка"), ("/find", "найти человека"), ("/help", "помощь")]])
    if CFG.wa_enabled:
        threading.Thread(target=wa_loop, daemon=True).start()
    start_leads_bot()
    log.info("bot started")
    poll("tg_offset")


_leads_started = False


def start_leads_bot() -> None:
    """Второй бот (Aida Leads): те же кнопки и команды, ответы идут в него же."""
    global _leads_started
    if _leads_started or not CFG.tg_leads_token:
        return
    _leads_started = True

    def run():
        with tg.leads():
            poll("tg_offset_leads")
    threading.Thread(target=run, daemon=True).start()


def poll(offset_key: str) -> None:
    offset = db.kv_get(offset_key, 0)
    while True:
        try:
            updates = tg.api("getUpdates", timeout=60, offset=offset, allowed_updates=["message", "callback_query"])
        except Exception as e:
            log.warning("getUpdates: %s", e)
            if "Conflict" in str(e) or "terminated by other getUpdates" in str(e):
                # этим же ботом пользуется другая программа: кнопки и сообщения в нём до нас не доходят
                db.kv_set(f"{offset_key}_conflict" if offset_key != "tg_offset_leads" else "leads_poll_conflict",
                          time.strftime("%Y-%m-%d %H:%M"))
                time.sleep(60)
            else:
                time.sleep(5)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            db.kv_set(offset_key, offset)
            try:
                handle(u)
            except Exception:
                log.error(traceback.format_exc())
                try:
                    tg.system("bot error, see journalctl -u followup-bot")
                except Exception:
                    pass


if __name__ == "__main__":
    main()
