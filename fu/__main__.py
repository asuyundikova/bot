"""CLI: python -m fu <команда>. Этим же пользуются таймеры systemd и агент Claude Code на сервере."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path


def main(argv=None):
    p = argparse.ArgumentParser(prog="fu", description="Follow-up: контакты, очередь, новости")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("bot", help="запустить Telegram-бота (long polling)")
    sub.add_parser("check", help="проверить настройки: Telegram, Google, Claude")
    imp = sub.add_parser("import", help="разобрать data/inbox (+ файлы из аргументов) и лиды")
    imp.add_argument("files", nargs="*", type=Path)
    sub.add_parser("leads", help="только лиды из таблицы партнёра")
    q = sub.add_parser("queue", help="собрать очередь и отправить карточки в Telegram")
    q.add_argument("--limit", type=int)
    q.add_argument("--dry", action="store_true", help="только показать, кого выберет, без LLM и Telegram")
    sub.add_parser("news", help="собрать новости с каналов")
    sub.add_parser("stats", help="сводка в Telegram")
    sub.add_parser("sources", help="проверить источники новостей (без LLM)")
    sub.add_parser("status", help="отчёт о состоянии (без персональных данных)")
    sub.add_parser("inbox-key", help="открытый ключ сервера для зашифрованной передачи секрета")
    sub.add_parser("unseal", help="расшифровать deploy/sealed.txt в .env (только разрешённые настройки)")
    j = sub.add_parser("jobs", help="запустить задачи: all | crm_sync news crm_watch crm_evening queue report")
    j.add_argument("names", nargs="+")
    j.add_argument("--notify", action="store_true", help="итог прислать в Telegram")
    sub.add_parser("crm-sync", help="лиды из CRM -> список контактов (план Б+В)")
    sub.add_parser("crm-watch", help="новые лиды CRM -> Telegram")
    sub.add_parser("crm-evening", help="вечернее напоминание по CRM")
    sub.add_parser("crm-check", help="проверить доступ к CRM")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if a.cmd == "bot":
        from .bot import main as bot_main
        bot_main()
    elif a.cmd == "check":
        sys.exit(check())
    elif a.cmd == "import":
        from . import importer
        if a.files:
            importer.import_files(a.files)
        out = {"chats": importer.import_inbox()}
        try:
            out["leads"] = importer.import_leads()
        except Exception as e:
            out["leads"] = {"error": str(e)}
        print(json.dumps(out, ensure_ascii=False, indent=2))
    elif a.cmd == "leads":
        from . import importer
        print(json.dumps(importer.import_leads(), ensure_ascii=False, indent=2))
    elif a.cmd == "queue":
        from . import queue, rules
        from .store import get_store
        if a.dry:
            rows = get_store().all()
            for r in rules.pick(rows, a.limit):
                print(f"{r.get('name')}\t+{r.get('phone')}\t{r.get('role')}\tприоритет {r.get('priority')}\t"
                      f"последний контакт {r.get('last_contact')}")
            blocked = Counter_why(rows)
            print("\nне попали:", json.dumps(blocked, ensure_ascii=False))
        else:
            print(json.dumps(queue.build(a.limit), ensure_ascii=False, indent=2))
    elif a.cmd == "news":
        from . import news, tg
        res = news.collect()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if res["errors"]:
            tg.system("news errors: " + "; ".join(res["errors"])[:1500])
    elif a.cmd == "sources":
        from . import news
        for r in news.check_sources():
            print(("OK  " if r["ok"] else "ERR ") + f"{r['source']:<24} {r['kind']:<4} {r['items']:>3}  {r['newest']}")
    elif a.cmd == "jobs":
        from . import jobs, tg
        res = jobs.run(a.names)
        print("\n".join(res))
        tg.system("jobs: " + " | ".join(res))          # итог задач — в служебный журнал (его видно в отчёте)
    elif a.cmd == "inbox-key":
        from .sealed import public_pem
        print(public_pem(), end="")
    elif a.cmd == "unseal":
        from . import sealed, tg
        changed = sealed.unseal_all()
        if changed:
            tg.system("unsealed: " + ", ".join(changed))
            print("changed")
    elif a.cmd == "status":
        from .status import build
        print(build(), end="")
    elif a.cmd.startswith("crm"):
        from .config import CFG
        if not CFG.crm_enabled and a.cmd != "crm-check":
            print("FU_CRM_ENABLED=0 — пропускаю")
            return
        from . import crm, crm_jobs
        if a.cmd == "crm-sync":
            print(json.dumps(crm.sync(), ensure_ascii=False, indent=2))
        elif a.cmd == "crm-watch":
            print("новых лидов:", crm_jobs.watch())
        elif a.cmd == "crm-evening":
            print(json.dumps(crm_jobs.evening(), ensure_ascii=False))
        else:
            p = crm.call("my_pipeline")
            print("OK, статусы:", ", ".join(f"{x['status']} {x['leads']}" for x in p.get("statuses", [])))
    elif a.cmd == "stats":
        from .bot import cmd_stats
        cmd_stats([])


def Counter_why(rows):
    from collections import Counter

    from . import rules
    c = Counter()
    for r in rows:
        w = rules.why_not(r)
        if w:
            c[w.split(" 20")[0]] += 1
    return dict(c)


def check() -> int:
    from .config import CFG
    ok = True

    def say(flag, text):
        nonlocal ok
        ok &= flag
        print(("✅ " if flag else "❌ ") + text)

    # Telegram
    try:
        from . import tg
        me = tg.api("getMe")
        say(True, f"Telegram-бот @{me['username']}")
        say(CFG.tg_owner_id != 0, f"FU_TG_OWNER_ID = {CFG.tg_owner_id or 'не задан — напиши боту /start, он пришлёт id'}")
    except Exception as e:
        say(False, f"Telegram: {e}")
    # Google
    if CFG.contacts_sheet_id:
        try:
            from .store import get_store
            n = len(get_store().all())
            say(True, f"Google-таблица contacts доступна, строк: {n}")
        except Exception as e:
            say(False, f"Google-таблица contacts: {e!r}")
    else:
        print("⚠️  FU_CONTACTS_SHEET_ID не задан — контакты будут в data/contacts.csv")
    if CFG.leads_sheet_id:
        try:
            import gspread
            gc = gspread.service_account(filename=CFG.google_sa_json)
            ws = gc.open_by_key(CFG.leads_sheet_id).get_worksheet(0)
            header = ws.row_values(1)
            from .importer import map_lead_columns
            m = map_lead_columns(header)
            say(bool(m["phone"]), f"Таблица лидов: колонки {header}; распознано: "
                                  + ", ".join(f"{k}={[header[i] for i in v]}" for k, v in m.items()))
        except Exception as e:
            say(False, f"Таблица лидов: {e!r}")
    # Claude
    try:
        from . import llm
        r = llm.ask_json("Ответь ok=true", {"type": "object", "properties": {"ok": {"type": "boolean"}},
                                            "required": ["ok"]}, timeout=120)
        say(bool(r.get("ok")), f"Claude Code отвечает (модель {CFG.claude_model})")
    except Exception as e:
        say(False, f"Claude Code: {e}")
    from .news import load_sources
    print("Источники новостей:", len(load_sources()), "(проверка: python -m fu sources)")
    return 0 if ok else 1


if __name__ == "__main__":
    main()
