# Follow-up система Аиды (брокер по недвижимости, Дубай)

Ты — агент на VPS. Этот репозиторий — система follow-up: единый список клиентов и брокеров,
еженедельная очередь персональных сообщений в WhatsApp (через Аиду, вручную) и база новостей-поводов.

## Как устроено
- `fu/` — Python-пакет, запуск `.venv/bin/python -m fu <команда>`.
- Контакты — Google-таблица (лист `contacts`, журнал — лист `log`). Источник правды. Если таблица не настроена — `data/contacts.csv`.
- `data/chats/*.txt` — нормализованные переписки WhatsApp (читай их, чтобы понять контекст человека).
- `data/news/YYYY-MM-DD.md` — новости дня с метками; полная база — таблица `news` в `data/state.db`.
- `sources.txt` — источники новостей: Telegram-каналы и сайты (RSS / sitemap / страница раздела).
- `rules.md` — правила follow-up. Жёсткие лимиты дублируются в `fu/rules.py`.
- Отдельный Telegram-бот follow-up (`followup-bot.service`): карточки с кнопкой «Открыть в WhatsApp» и отметками.
- Таймеры: `followup-news.timer` (каждый день 07:10 Dubai), `followup-queue.timer` (понедельник 09:40 Dubai).
- LLM-вызовы идут через `claude -p` (подписка), см. `fu/llm.py`.
- WhatsApp-мост `wa/bridge.mjs` (`followup-wa.service`, Node, Baileys) — ТОЛЬКО ЧТЕНИЕ, пишет `data/wa/events.jsonl`; бот разбирает его (`fu/wa_live.py`). Никогда не добавлять в мост отправку сообщений, отметки «прочитано» или присутствие.
- Westcore CRM — через MCP-коннектор Claude Code (`fu/crm.py`, `fu/crm_jobs.py`). Таймеры: `followup-crm-watch` (новые лиды каждые 20 мин), `followup-crm-evening` (19:30), `followup-crm-sync` (07:30).

## Команды
```
.venv/bin/python -m fu check          # проверить Telegram / Google / Claude
.venv/bin/python -m fu import [файлы] # разобрать data/inbox + лиды
.venv/bin/python -m fu queue --dry    # кого выберет очередь (без LLM)
.venv/bin/python -m fu queue          # собрать и отправить очередь
.venv/bin/python -m fu news           # собрать новости
.venv/bin/python -m fu crm-check      # доступ к CRM
.venv/bin/python -m fu crm-sync       # лиды CRM -> список (план Б+В)
.venv/bin/python -m fu sources        # проверить источники (без LLM); нерабочие — закомментировать в sources.txt
journalctl -u followup-bot -n 100     # журнал бота
journalctl -u followup-wa -n 100      # журнал WhatsApp-моста
systemctl list-timers 'followup-*'
```

## Обновление
```
cd /opt/followup && git pull && .venv/bin/pip install -q -r requirements.txt && sudo systemctl restart followup-bot
```

## Нельзя
- Никогда не отправлять сообщения в WhatsApp автоматически. Только карточки Аиде — она отправляет сама.
- Не писать людям со статусом `do_not_contact`, `closed`, `excluded`, `paused`.
- В CRM писать (заметка, статус) только по кнопке Аиды. Никогда: удалять, переназначать, слать письма, переводить в Lead Pool.
- Не обещать доходность и рост цен, не выдумывать цены и наличие.
- Не коммитить `.env`, `secrets/`, `data/` (там телефоны и переписки клиентов).
