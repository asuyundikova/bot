"""Отчёт о состоянии сервера для ветки vps-status. Без персональных данных: только службы, счётчики, ошибки с маской."""
from __future__ import annotations

import re
import subprocess
from datetime import datetime

from .config import CFG, ROOT

UNITS = ["followup-bot.service", "followup-wa.service", "followup-wa2.service", "followup-news.timer", "followup-queue.timer",
         "followup-crm-sync.timer", "followup-crm-watch.timer", "followup-crm-evening.timer",
         "followup-autodeploy.timer", "followup-report.timer"]
_MASK = [
    (re.compile(r"\+?\d[\d\s\-()]{6,}\d"), "<num>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "<email>"),
    (re.compile(r"«[^»]*»"), "<text>"),
]


_KEYDUMP = re.compile(r"Buffer|Key|Ratchet|indexInfo|registrationId|chainKey|session", re.I)


def drop_dumps(s: str) -> str:
    """Журнал может содержать распечатки объектов (ключи сессий WhatsApp). В публичный отчёт — только обычные строки:
    без отступа, без скобок-обёрток и без слов про ключи."""
    out = []
    for ln in s.splitlines():
        t = ln.strip()
        if ln[:1] in (" ", "\t") or t in ("{", "}", "},", "[", "]", "],") or t.endswith(": {") or t.endswith(": ["):
            continue
        if _KEYDUMP.search(ln) and ("<" in ln or "{" in ln):
            continue
        out.append(ln)
    return "\n".join(out)


def mask(s: str) -> str:
    s = drop_dumps(s)
    for rx, rep in _MASK:
        s = rx.sub(rep, s)
    return s


def _kv(key: str):
    try:
        from . import db
        return db.kv_get(key)
    except Exception:
        return None


def _run(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip()
    except Exception as e:
        return f"({e})"


def _unit(u: str) -> str:
    props = _run(["systemctl", "show", u, "-p", "ActiveState,SubState,Result,LastTriggerUSec,NextElapseUSecRealtime,"
                  "UnitFileState"])
    d = dict(line.split("=", 1) for line in props.splitlines() if "=" in line)
    if u.endswith(".timer"):
        return (f"| {u} | {d.get('UnitFileState', '?')} / {d.get('ActiveState', '?')} | последний: "
                f"{d.get('LastTriggerUSec') or '—'} | следующий: {d.get('NextElapseUSecRealtime') or '—'} |")
    return f"| {u} | {d.get('UnitFileState', '?')} / {d.get('ActiveState', '?')} ({d.get('SubState', '')}) | " \
           f"result: {d.get('Result', '')} | |"


def build() -> str:
    lines = [f"# Состояние VPS — {datetime.now():%Y-%m-%d %H:%M} (время сервера)", ""]
    sha = _run(["git", "-C", str(ROOT), "log", "-1", "--format=%h %s"])
    lines += [f"Версия кода: `{mask(sha)}`", "",
              "| служба | состояние | | |", "|---|---|---|---|"]
    lines += [_unit(u) for u in UNITS]
    lines += ["", "## Настройки (без значений секретов)"]
    lines.append(f"- CRM: {'вкл' if CFG.crm_enabled else 'выкл'}, префикс `{CFG.crm_tool_prefix}`")
    lines.append(f"- WhatsApp-мост: {'вкл' if CFG.wa_enabled else 'выкл'}, отправка: {'вкл' if CFG.wa_send else 'выкл'}")
    lines.append(f"- Помощник: {CFG.copilot_mode}, модель {CFG.copilot_model}, Reelly: `{CFG.reelly_server or 'нет'}`")
    lines.append(f"- Бот Aida Leads (карточки клиентов): {'подключён' if CFG.tg_leads_token else 'НЕ подключён — токен не прислан боту'}"
                 + (f"; конфликт опроса: {db_note}" if (db_note := _kv('leads_poll_conflict')) else ""))
    lines.append(f"- Google-таблица: {'да' if CFG.contacts_sheet_id else 'нет (CSV)'}; Telegram owner: "
                 f"{'задан' if CFG.tg_owner_id else 'НЕ задан'}")
    try:
        from collections import Counter

        from . import db
        from .store import get_store
        rows = get_store().all()
        st = Counter(r.get("status") or "new" for r in rows)
        with db.conn() as c:
            news_n = c.execute("SELECT count(*) FROM news WHERE relevant=1").fetchone()[0]
            cards = Counter(r["status"] for r in c.execute("SELECT status FROM cards"))
        lines += ["", "## Счётчики",
                  f"- контактов: {len(rows)} ({', '.join(f'{k} {v}' for k, v in st.most_common())})",
                  f"- новостей в базе: {news_n}",
                  f"- карточек follow-up: {dict(cards)}"]
        from . import wa_live
        w = wa_live.status()
        lines.append(f"- WhatsApp: {w['state']} {w['code'] or ''} с {w['since']}, чатов {w['chats']}, "
                     f"история {'загружена' if w['history_done'] else 'нет'}")
        try:
            from . import agencies, regroup
            lines.append(f"- Список агентств (в группе / была в OBG / нет): {agencies.stats() or 'не загружен'}")
            from . import coach
            cs = coach.state()
            lines.append("- Обучение: " + (f"{'идёт' if cs.get('active') else 'на паузе'}, старт {cs.get('start')}, "
                                           f"неделя {coach.week()}, урок в {cs.get('morning', '08:15')}, последние события: "
                                           f"{cs.get('last')}" if cs.get("start") else "не запущено"))
            try:        # к каким коннекторам подключён Claude на сервере (имена и состояние, без ключей)
                import re as _re
                import subprocess as _sp2
                r = _sp2.run([CFG.claude_bin, "mcp", "list"], capture_output=True, text=True, timeout=90)
                rows = [_re.sub(r"https?://\S+", "<url>", x.strip())[:160] for x in (r.stdout + r.stderr).splitlines()
                        if x.strip() and not x.lower().startswith("checking")]
                lines.append("- Коннекторы Claude на сервере: " + (" | ".join(rows[:15]) or "список пуст"))
            except Exception as ex:
                lines.append(f"- Коннекторы Claude на сервере: не прочиталось ({type(ex).__name__})")
            try:        # группа OBG с темами (бот AIDA Groups): что уже сделано и чего ему не хватает
                import json as _json
                import subprocess as _sp
                ot = CFG.data_dir / "obg_topics.json"
                o = _json.loads(ot.read_text(encoding="utf-8")) if ot.exists() else None
                svc = _sp.run(["systemctl", "is-active", "followup-samana.service"], capture_output=True, text=True).stdout.strip()
                lines.append(f"- Группа OBG с темами: служба {svc}; " + ("бот ещё не начинал" if o is None else
                             f"группа найдена: {'да' if o.get('chat_id') else 'нет'}, тем проектов: {len(o.get('topics') or {})}, "
                             f"в очереди: {len(o.get('queue') or [])}, Availability: {'есть' if o.get('avail_thread') else 'нет'}, "
                             f"готово: {'да' if o.get('done') else 'нет'}, чего не хватает: {o.get('told') or '—'}, "
                             f"ошибки: {o.get('failed') or '—'}"))
                bf, bl = CFG.data_dir / "obg_brochures.json", CFG.data_dir / "obg_brochures_last.json"
                lines.append(f"- Брошюры OBG в темах: {len(_json.loads(bf.read_text(encoding='utf-8'))) if bf.exists() else 0}; "
                             f"последний запуск: {bl.read_text(encoding='utf-8')[:600] if bl.exists() else 'не было'}")
                mf, ml = CFG.data_dir / "obg_media.json", CFG.data_dir / "obg_media_last.json"
                lines.append(f"- Фото/видео/планировки OBG в темах: {len(_json.loads(mf.read_text(encoding='utf-8'))) if mf.exists() else 0}; "
                             f"последний запуск: {ml.read_text(encoding='utf-8')[:900] if ml.exists() else 'не было'}")
                rl = CFG.data_dir / "obg_restyle_last.json"
                lines.append(f"- Темы OBG в стиле Аиды: {rl.read_text(encoding='utf-8')[:1200] if rl.exists() else 'не запускалось'}")
                gf = CFG.data_dir / "tg_groups.json"
                if gf.exists():
                    lines.append(f"- Telegram-группы, где состоит AIDA Groups: {len(_json.loads(gf.read_text(encoding='utf-8')))}")
            except Exception as ex:
                lines.append(f"- Группа OBG с темами: не прочиталось ({type(ex).__name__})")
            lines.append(f"- Группы WhatsApp, где состоит номер: {len(regroup.joined_groups())}; "
                         f"возврат в группы: {regroup.stats()} (joined = уже в группе)")
        except Exception as e:
            lines.append(f"- группы: {mask(str(e))[:120]}")
        if CFG.wa_phone2:
            w2 = wa_live.status("2")
            lines.append(f"- WhatsApp, второй номер: {w2['state']} {w2['code'] or ''} с {w2['since']}; "
                         f"ошибка: {mask(str(w2.get('error') or ''))}")
        if w["state"] != "open":
            lines.append(f"  - ошибка: {mask(str(w.get('error') or ''))}; дошло до кода/QR: {w.get('qr')}; "
                         f"вариант: {w.get('browser')}; версия WA: {w.get('version')}")
    except Exception as e:
        lines.append(f"- счётчики недоступны: {mask(str(e))[:200]}")
    errs = _run(["journalctl", "-u", "followup-*", "--since", "-2h", "-p", "warning", "-o", "cat", "-n", "40",
                 "--no-pager"])
    lines += ["", "## Предупреждения и ошибки за 2 часа (номера, почта и тексты скрыты)", "```",
              mask(errs)[-6000:] or "нет", "```"]
    syslog = CFG.data_dir / "system.log"
    if syslog.exists():
        tail = syslog.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
        lines += ["", "## Служебный журнал (последние 40 записей)", "```", mask("\n".join(tail)), "```"]
    if CFG.wa_enabled:  # журнал моста — его выход «успешный», поэтому в падения он не попадает
        wa_log = _run(["journalctl", "-u", "followup-wa", "-n", "20", "-o", "cat", "--no-pager"])
        lines += ["", "### followup-wa: последние строки", "```", mask(wa_log)[-2500:] or "пусто", "```"]
    # что было перед каждым падением за 2 часа (traceback пишется с обычным приоритетом и выше не попадает)
    for u in UNITS:
        svc = u.replace(".timer", ".service")
        log = _run(["journalctl", "-u", svc, "--since", "-2h", "-o", "cat", "--no-pager"])
        if "Failed with result" in log or "Traceback" in log:
            lines_ = log.splitlines()
            idx = [i for i, l in enumerate(lines_) if "Traceback" in l or "Failed with result" in l]
            chunk = "\n".join(lines_[max(0, idx[-1] - 25): idx[-1] + 3])
            lines += ["", f"### {svc}: последнее падение за 2 часа", "```", mask(chunk)[-3000:], "```"]
    # у упавших служб — хвост журнала (traceback пишется с обычным приоритетом и выше не попадает)
    for u in UNITS:
        svc = u.replace(".timer", ".service")
        res = _run(["systemctl", "show", svc, "-p", "Result", "--value"])
        if res and res not in ("success", ""):
            tail = _run(["journalctl", "-u", svc, "-n", "25", "-o", "cat", "--no-pager"])
            lines += ["", f"### {svc}: {res}", "```", mask(tail)[-3000:], "```"]
    return "\n".join(lines) + "\n"
