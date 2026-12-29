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


def _demo():
    """Две карточки-примера с вымышленным клиентом — показать, как выглядят и копируются тексты."""
    from . import copilot, queue, tg
    card = {"id": 0, "key": "demo", "name": "Олег (ПРИМЕР)", "phone": "971500000000", "status": "pending",
            "text": "Олег, добрый день! Это Аида. Вы говорили, что вернётесь в конце октября. Sobha открыла продажи "
                    "новой башни в Hartland 2: 1–3BR, сдача Q4 2028, план 60/40. Скинуть планировки 2BR под ваш бюджет?",
            "reason": "искал 2BR в Sobha Hartland до 2.5M; новость о новой башне — повод"}
    row = {"role": "client", "interest": "2BR в Sobha Hartland, до 2.5M AED", "last_contact": "2026-10-02"}
    tg.send("👇 <b>Пример карточки follow-up</b> (клиент вымышленный, кнопки отметок в примере не работают)")
    tg.send(queue.card_text(card, row), [b for b in queue.card_buttons(card) if any("url" in x or "copy_text" in x for x in b)])
    d = {"id": 0, "key": "demo", "phone": "971500000000", "status": "draft",
         "reply": "Sara, hi! Found 2 options for a 2BR in Dubai Hills within AED 2.2M, both with 60/40 plans. "
                  "Shall I send floorplans?",
         "res": {"summary": "Ищет 2BR для жизни в Dubai Hills, бюджет до 2.2M, переезд через год.", "stage": "choosing",
                 "needs": {"budget": "до 2.2M AED", "areas": "Dubai Hills", "unit_types": "2BR", "purpose": "для жизни",
                           "timeline": "сдача до 2027", "payment": "план оплаты", "must_have": "", "other": ""},
                 "missing": ["нужна ли ипотека"], "flags": [],
                 "options": [{"project": "Проект A (пример)", "developer": "Emaar", "area": "Dubai Hills",
                              "unit": "2BR 1,150 sqft", "price": "AED 2.1M", "payment_plan": "60/40",
                              "handover": "Q2 2027", "why": "в бюджете и в районе", "source": "пример"}],
                 "reply": "", "reply_alt": "", "next_questions": [], "crm_note": ""}}
    tg.send("👇 <b>Пример карточки помощника</b>")
    tg.send(copilot.card_text(d, "Sara (ПРИМЕР)"),
            [b for b in copilot.buttons(d) if any("url" in x or "copy_text" in x for x in b)])
    return "Примеры карточек отправлены"


ACCEPTANCE = [
    "Сравни застройщиков Tarrad и Samana: что есть у каждого, чем отличаются по всем полям карточки застройщика, и "
    "отдельный вывод «на кого выгоднее работать» по моим критериям.",
    "Запрос клиента: 1BR за 700–800 тысяч дирхамов. Я по опыту ожидаю, что за этот бюджет найдутся только студии. "
    "Проверь по данным: есть ли 1BR в этом бюджете и где; если нет — что предложить взамен. Полный формат: вывод, три "
    "варианта с цифрами, текст для WhatsApp на английском, источники.",
]


def _acceptance():
    from . import assistant, tg
    for i, q in enumerate(ACCEPTANCE, 1):
        tg.send(f"🧪 <b>Приёмочный тест {i}</b>: {tg.esc(q[:120])}…")
        db_reset_session()
        assistant.render(assistant.ask(q))
    return "Приёмочные тесты отправлены"


def db_reset_session():
    from . import db
    db.kv_set("assistant_session", {})  # каждый тест — с чистого листа


def _find_exports():
    """Ищет на сервере выгрузку из ChatGPT (conversations.json, chat.html, архивы OpenAI) и материалы книги."""
    import os
    from . import tg
    roots = ["/root", "/home", "/opt", "/srv", "/var/www", "/tmp"]
    skip = {".venv", "node_modules", ".git", ".cache", "site-packages", "proc", "whisper"}
    hits = []
    for root in roots:
        for d, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if x not in skip and not x.startswith(".npm")]
            if d.count(os.sep) - root.count(os.sep) > 6:
                dirs[:] = []
                continue
            for f in files:
                low = f.lower()
                if (low in ("conversations.json", "chat.html", "message_feedback.json")
                        or "chatgpt" in low or "openai" in low
                        or (low.endswith((".zip", ".md", ".docx", ".pdf", ".txt"))
                            and any(w in low for w in ("брокер", "broker", "книг", "book", "аналитик", "analyt")))):
                    full = os.path.join(d, f)
                    try:
                        hits.append((full, os.path.getsize(full)))
                    except OSError:
                        pass
    if not hits:
        tg.send("🔎 Выгрузку из ChatGPT на сервере не нашла. Перетащи файл в чат с Claude или пришли боту.")
        return "Выгрузка не найдена"
    tg.send("🔎 <b>Нашла на сервере</b>:\n" + "\n".join(f"• <code>{tg.esc(h)}</code> ({sz // 1024} КБ)"
                                                        for h, sz in hits[:40]))
    return f"Найдено файлов: {len(hits)}"


def _wave(n):
    def run():
        from . import kb, tg
        tg.system(f"kb wave {n} started")
        r = kb.run_wave(n, notify=tg.system)
        tg.send(f"📚 Волна {n} готова: районов {r['areas']['count']}, застройщиков {r['developers']['count']}, "
                f"проектов {r['projects']['count']}; пустых полей: районы {r['areas']['empty_fields']}, "
                f"застройщики {r['developers']['empty_fields']}, проекты {r['projects']['empty_fields']}")
        return f"Волна {n} базы знаний собрана"
    return run


def _park_regroup():
    from . import reminders
    r = reminders.add(
        "Вернуться в группы агентств (Excel с моими группами, справочник по ссылке, контакты .vcf, старый номер)",
        "Возвращаемся к задаче «вернуться в группы агентств». Скажи коротко: что уже загружено (regroup: мои группы, "
        "справочник, контакты), чего не хватает, и что мне прислать или сказать, чтобы запустить. Проверь данные сам "
        "(python -m fu ... или файлы data/), без вопросов о технике.")
    return f"Напоминание про группы поставлено на {r['at'][:16].replace('T', ' ')}"


def _relink(inst):
    def run():
        from . import wa_live
        return f"WhatsApp{inst or ''}: привязка сброшена, код отправлен в Telegram" if wa_live.relink(inst) \
            else f"WhatsApp{inst or ''}: мост не перезапустился"
    return run


def _coach_invite():
    from . import coach
    coach.invite()
    return "Обучение: приглашение отправлено"


def _regroup_samana():
    from . import regroup, tg
    r = regroup.switch_to_samana()
    tg.send("🔁 Группы агентств переключены на Samana: в карточках теперь текст «давай сделаю группу Samana – "
            f"агентство». Вернула в очередь тёплых (ты в их группе OBG): {r['returned']}; обновила текст в "
            f"присланных карточках: {r['rewritten']}. Темп прежний, по воскресеньям карточек нет.")
    return f"Группы: режим Samana, возвращено {r['returned']}, обновлено карточек {r['rewritten']}"


def _groups_list():
    from . import regroup, tg
    out, n = regroup.export_groups()
    if not n:
        tg.send("Списка групп у меня нет — пришли Excel или фото со списком групп ещё раз.")
        return "Список групп: пусто"
    tg.send_file(out, f"👥 Все твои группы из списка OBG: {n}. Только названия и что с каждой сейчас, без телефонов.")
    return f"Список групп отправлен: {n}"


def _obg_media():
    from . import obg_media, tg
    r = obg_media.run()
    bad = "; ".join(f"{k.split(':')[0]} ({v})" for k, v in list(r["failed"].items())[:8])
    tg.send(f"🖼 Группа OBG: фото, видео и планировки разложены по темам — {r['sent']}"
            + (f", уже были — {r['skipped']}" if r["skipped"] else "") + (f"\n⚠️ Не получилось: {tg.esc(bad)}" if bad else ""))
    return f"OBG media: {r['sent']} sent, {len(r['failed'])} failed"


def _obg_restyle():
    from . import obg_restyle, tg
    r = obg_restyle.run()
    bad = "; ".join(f"{k} ({v})" for k, v in list(r["failed"].items())[:6])
    tg.send(f"🏠 Группа OBG: темы с материалами переименованы в твоём стиле — {r['renamed']}; пустых старых тем удалено — "
            f"{len(r['deleted'])}." + (f"\nНе трогала (без домика): {tg.esc(', '.join(r['kept'])[:300])}" if r["kept"] else "")
            + (f"\n⚠️ Не получилось: {tg.esc(bad)}" if bad else ""))
    return f"OBG restyle: renamed {r['renamed']}, deleted {len(r['deleted'])}, kept {len(r['kept'])}, failed {len(r['failed'])}"


def _obg_drop_latest():
    from . import obg_restyle, tg
    r = obg_restyle.run(only_delete=["Latest Availabilities"])
    bad = "; ".join(f"{k} ({v})" for k, v in list(r["failed"].items())[:4])
    tg.send("🧹 Группа OBG: тема «Latest Availabilities» удалена." if r["deleted"] else
            f"⚠️ Группа OBG: тему «Latest Availabilities» удалить не получилось: {tg.esc(bad)}")
    return f"OBG drop latest: deleted {r['deleted']}, failed {r['failed']}"


def _card_phone():
    """Номер Аиды в тексте карточек «вернуться в группы»: из .env (FU_CARD_PHONE, приходит зашифрованным)."""
    import os

    from . import db, regroup, tg
    from .config import ROOT
    num = ""
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines() if (ROOT / ".env").exists() else []:
        if line.startswith("FU_CARD_PHONE="):
            num = line.split("=", 1)[1].strip()
    num = num or os.environ.get("FU_CARD_PHONE", "")
    if not num:
        return "Номер для карточек: настройка не пришла"
    regroup.set_settings(new_phone=num)
    with db.conn() as c:
        cards = [r["agency_key"] for r in c.execute("SELECT agency_key FROM rg_targets WHERE status='card'")]
    for k in cards:
        regroup.update(k, text=regroup.write_text(regroup.get(k)))
    tg.send(f"📱 В карточках групп агентств теперь твой номер {regroup.new_phone()} — «добавьте мой новый номер …». "
            f"Обновила текст в уже присланных карточках: {len(cards)}. Пишешь по-прежнему с рабочего номера.")
    return f"Номер для карточек обновлён, карточек переписано: {len(cards)}"


def _muse_next():
    from . import muse
    why = muse.next_regroup()
    if why:
        from . import tg
        tg.send("✋ Первое задание для Muse не подготовила: " + tg.esc(why))
    return f"Задание для Muse: {why or 'карточка отправлена Аиде'}"


def _groups_admins():
    from . import regroup, tg
    out, n, k = regroup.export_groups(admins=True)
    if not n:
        tg.send("Списка групп у меня нет — пришли Excel или фото со списком групп ещё раз.")
        return "Список групп с админами: пусто"
    tg.send_file(out, f"👥 Твои группы OBG с админами: групп {n}, админ известен у {k}. По остальным {n - k} "
                      "админа в моих данных нет — колонки пустые.")
    return f"Список групп с админами отправлен: {n}, с админом {k}"


def _regroup_obg():
    from . import regroup, tg
    r = regroup.switch_to_obg()
    tg.send("🔁 Группы агентств снова в режиме OBG: карточки только по группам, где тебя нет, текст — «Это Аида с OBG… "
            f"добавь мой новый номер». Убрала карточки по группам, где ты уже состоишь: {r['skipped']}; "
            f"вернула прежний текст в остальных: {r['rewritten'] - r['skipped'] if r['rewritten'] >= r['skipped'] else 0}.")
    return f"Группы: режим OBG, снято как «уже в группе» {r['skipped']}, карточек переписано {r['rewritten']}"


def _obg_brochures():
    from . import obg_brochures, tg
    r = obg_brochures.run()
    bad = r["failed"]
    tg.send(f"📎 Брошюры OBG разложены по темам: {r['sent']}" + (f", уже были: {r['skipped']}" if r["skipped"] else "")
            + (f". Не получилось ({len(bad)}): " + "; ".join(f"{k} — {v}" for k, v in list(bad.items())[:8]) if bad else "."))
    return f"Брошюры OBG: отправлено {r['sent']}, пропущено {r['skipped']}, ошибок {len(bad)}" + (
        " (" + "; ".join(f"{k}: {v}" for k, v in list(bad.items())[:6]) + ")" if bad else "")


def _contacts_sheet():
    from . import callsheet
    src = callsheet.latest_vcf()
    callsheet.send()
    return "Таблица контактов для обзвона: " + ("отправлена" if src else "файла контактов на сервере нет")


def _coach_start():
    """Аида попросила начать обучение (в облачном чате): запуск без кнопки, первый урок — завтра утром."""
    from . import coach, tg
    was = coach.state()
    st = coach.start()
    if was.get("active") and was.get("start"):
        return f"Обучение уже идёт с {was['start']}"
    tg.send(f"🎓 <b>Обучение запущено.</b> Неделя {coach.week()}. Первый урок — завтра в {st.get('morning', '08:15')} "
            "(текст + голос, можно слушать по дороге). По воскресеньям уроков нет — только отчёт недели в 19:00.\n"
            "Другое время: «урок в 7:30». Урок прямо сейчас: «дай урок». Тренировка: «давай тренировку».")
    return f"Обучение запущено, урок в {st.get('morning', '08:15')}"


def _agencies_mark():
    from . import agencies
    return f"Список агентств: отметки групп пересчитаны — {agencies.mark_groups()}"


JOBS = {
    "agencies_mark": ("Список агентств: пересчитать отметки групп", _agencies_mark, lambda: True),
    "obg_brochures": ("Брошюры OBG в темы группы", _obg_brochures, lambda: True),
    "regroup_obg": ("Группы агентств: режим OBG (только где меня нет)", _regroup_obg, lambda: True),
    "regroup_samana": ("Группы агентств: режим Samana", _regroup_samana, lambda: True),
    "obg_media": ("Фото, видео и планировки OBG -> темы группы", _obg_media, lambda: True),
    "obg_restyle": ("Группа OBG: темы в стиле Аиды, пустые старые удалить", _obg_restyle, lambda: True),
    "obg_drop_latest": ("Группа OBG: удалить тему Latest Availabilities", _obg_drop_latest, lambda: True),
    "card_phone": ("Номер Аиды в тексте карточек групп", _card_phone, lambda: True),
    "muse_next": ("Следующее задание для Muse (карточкой)", _muse_next, lambda: True),
    "groups_admins": ("Список моих групп с админами", _groups_admins, lambda: True),
    "groups_list": ("Список моих групп файлом", _groups_list, lambda: True),
    "contacts_sheet": ("Таблица контактов для обзвона", _contacts_sheet, lambda: True),
    "coach_start": ("Обучение: запустить", _coach_start, lambda: True),
    "coach_invite": ("Обучение: предложить начать", _coach_invite, lambda: True),
    "crm_sync": ("Обновить список из CRM", _crm_sync, lambda: CFG.crm_enabled),
    "news": ("Собрать новости", _news, lambda: True),
    "crm_watch": ("Проверить новые лиды", _crm_watch, lambda: CFG.crm_enabled),
    "crm_evening": ("Вечернее напоминание CRM", _crm_evening, lambda: CFG.crm_enabled),
    "queue": ("Собрать очередь follow-up", _queue, lambda: True),
    "report": ("Отчёт о состоянии", _report, lambda: True),
    "demo": ("Примеры карточек", _demo, lambda: True),
    "wa_relink": ("Привязать WhatsApp заново (основной номер)", _relink(""), lambda: CFG.wa_enabled),
    "wa2_relink": ("Привязать второй номер WhatsApp", _relink("2"), lambda: bool(CFG.wa_phone2)),
    "acceptance": ("Приёмочные тесты аналитика", _acceptance, lambda: True),
    "find_exports": ("Поиск выгрузки ChatGPT", _find_exports, lambda: True),
    "park_regroup": ("Напоминание: группы агентств", _park_regroup, lambda: True),
    "kb_wave1": ("База знаний: волна 1", _wave(1), lambda: True),
    "kb_wave2": ("База знаний: волна 2", _wave(2), lambda: True),
    "kb_wave3": ("База знаний: волна 3", _wave(3), lambda: True),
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
