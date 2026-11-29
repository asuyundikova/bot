# Состояние VPS — 2027-01-02 21:58 (время сервера)

Версия кода: `682e669 Merge remote-tracking branch 'origin/claude/lucid-allen-f2j9fz' into claude/lucid-allen-f2j9fz`

| служба | состояние | | |
|---|---|---|---|
| followup-bot.service | enabled / active (running) | result: success | |
| followup-wa.service | enabled / active (running) | result: success | |
| followup-wa2.service | enabled / inactive (dead) | result: success | |
| followup-news.timer | enabled / active | последний: Sat 2027-01-02 03:10:01 UTC | следующий: Sun 2027-01-03 03:10:00 UTC |
| followup-queue.timer | enabled / active | последний: Sat 2027-01-02 05:40:07 UTC | следующий: Sun 2027-01-03 05:40:00 UTC |
| followup-crm-sync.timer | enabled / active | последний: Sat 2027-01-02 03:30:07 UTC | следующий: Sun 2027-01-03 03:30:00 UTC |
| followup-crm-watch.timer | enabled / active | последний: Sat 2027-01-02 18:40:07 UTC | следующий: Sun 2027-01-03 04:00:00 UTC |
| followup-crm-evening.timer | enabled / active | последний: Sat 2027-01-02 15:30:07 UTC | следующий: Sun 2027-01-03 15:30:00 UTC |
| followup-autodeploy.timer | enabled / active | последний: Sat 2027-01-02 21:57:13 UTC | следующий: — |
| followup-report.timer | enabled / active | последний: Sat 2027-01-02 21:58:03 UTC | следующий: — |

## Настройки (без значений секретов)
- CRM: вкл, префикс `mcp__claude_ai_westcore__`
- WhatsApp-мост: вкл, отправка: вкл
- Помощник: auto, модель sonnet, Reelly: `mcp__reelly`
- Бот Aida Leads (карточки клиентов): подключён
- Google-таблица: нет (CSV); Telegram owner: задан

## Счётчики
- контактов: 303 (active 301, excluded 2)
- новостей в базе: 521
- карточек follow-up: {'expired': 140}
- WhatsApp: open  с 2027-01-02 21:47, чатов 234, история загружена
- Список агентств (в группе / была в OBG / нет): {'in': 66, 'none': 9580, 'obg': 154}
- Обучение: идёт, старт 2026-12-25, неделя 2, урок в 08:15, последние события: {'morning': '2027-01-02', 'plan': '2027-01-02', 'evening': '2027-01-02', 'weekly': '2026-12-27'}
- Коннекторы Claude на сервере: reelly: <url> (HTTP) - ✔ Connected
- Группа OBG с темами: служба active; группа найдена: да, тем проектов: 11, в очереди: 0, Availability: есть, готово: да, чего не хватает: —, ошибки: —
- Брошюры OBG в темах: 11; последний запуск: {"sent": 0, "skipped": 11, "failed": {}}
- Фото/видео/планировки OBG в темах: 40; последний запуск: {"sent": 18, "skipped": 22, "failed": {}}
- Темы OBG в стиле Аиды: {"at": "2026-12-29 14:28", "top": 332, "found": 13, "renamed": 11, "deleted": ["THE LX - Arjan, Offices & Retails", "ARTHOUSE RESIDENCES - Al Marjan, RAK", "AETERNITAS FRANCK MULLER - Dubai Marina", "VYB - Business Bay", "VELOR - Downtown District", "ONE RESIDENCE - Downtown", "DOUBLETREE by HILTON - Jumeirah Garden City", "UNO LUXE - Al Marjan, RAK", "W RESIDENCES - Al Marjan, RAK", "GOLF GROVE - IMPZ (Production City)", "JW MARRIOTT RESIDENCES - Al Marjan, RAK", "PALAZZO TISSOLI - Al Marjan, RAK"], "kept": ["Latest Availabilities"], "failed": {}}
- Telegram-группы, где состоит AIDA Groups: 2
- Группы WhatsApp, где состоит номер: 505; возврат в группы: {'card': 106, 'joined': 41, 'replied': 1, 'sent': 11, 'skipped': 8, 'todo': 37} (joined = уже в группе)
- WhatsApp, второй номер: close 401 с 2026-12-19 13:01; ошибка: Connection Failure

## Предупреждения и ошибки за 2 часа (номера, почта и тексты скрыты)
```
нет
```

## Служебный журнал (последние 40 записей)
```
<num>:26 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:26 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:31 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:31 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:36 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:36 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:41 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:41 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:46 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:46 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:51 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:51 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:56 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:56 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:57 wa: ✅ WhatsApp подключён. Читаю личные чаты; отправляю только то, что ты подтвердишь в боте.
<num>:01 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:01 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:06 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:06 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:11 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:11 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:16 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:17 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:22 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:22 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:27 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:27 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:32 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:32 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:37 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:37 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:42 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:42 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:47 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:47 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:47 wa: ✅ WhatsApp подключён. Читаю личные чаты; отправляю только то, что ты подтвердишь в боте.
<num>:52 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:52 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:57 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:57 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
```

### followup-wa: последние строки
```
{"level":50,"time":<num>,"pid":642,"hostname":"srv2211478","reasonNode":{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A0716BC<num>BC377AEA1DD02157"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A0716BC<num>BC377AEA1DD02157"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
{"level":50,"time":<num>,"pid":642,"hostname":"srv2211478","reasonNode":{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A0716BC<num>BC377AEA1DD02157"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A0716BC<num>BC377AEA1DD02157"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
{"level":40,"time":<num>,"pid":642,"hostname":"srv2211478","msgId":"15917.<num>","msg":"timed out waiting for message"}
{"level":50,"time":<num>,"pid":642,"hostname":"srv2211478","reasonNode":{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A0716BC<num>BC377AEA1DD02157"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A0716BC<num>BC377AEA1DD02157"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
{"level":50,"time":<num>,"pid":642,"hostname":"srv2211478","reasonNode":{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A141A5E14A3465880B0CE7842D0BF0C"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A141A5E14A3465880B0CE7842D0BF0C"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
{"level":50,"time":<num>,"pid":642,"hostname":"srv2211478","reasonNode":{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A904F9B2F134550A1B4777A70DA8321"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"2A904F9B2F134550A1B4777A70DA8321"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
```

### followup-crm-sync.service: exit-code
```
File "<frozen runpy>", line 88, in _run_code
fu.crm.CRMError: mcp__claude_ai_westcore__list_my_leads: нет результата — коннектор CRM не подключён к Claude Code на сервере?
followup-crm-sync.service: Main process exited, code=exited, status=1/FAILURE
followup-crm-sync.service: Failed with result 'exit-code'.
Failed to start followup-crm-sync.service - Follow-up: crm-sync.
followup-crm-sync.service: Consumed 2.192s CPU time.
```

### followup-crm-watch.service: exit-code
```
File "/opt/followup/fu/__main__.py", line 104, in main
fu.crm.CRMError: mcp__claude_ai_westcore__list_my_leads: нет результата — коннектор CRM не подключён к Claude Code на сервере?
followup-crm-watch.service: Main process exited, code=exited, status=1/FAILURE
followup-crm-watch.service: Failed with result 'exit-code'.
Failed to start followup-crm-watch.service - Follow-up: crm-watch.
followup-crm-watch.service: Consumed 1.985s CPU time.
```

### followup-crm-evening.service: exit-code
```
File "/opt/followup/fu/__main__.py", line 106, in main
fu.crm.CRMError: mcp__claude_ai_westcore__list_my_leads: нет результата — коннектор CRM не подключён к Claude Code на сервере?
followup-crm-evening.service: Main process exited, code=exited, status=1/FAILURE
followup-crm-evening.service: Failed with result 'exit-code'.
Failed to start followup-crm-evening.service - Follow-up: crm-evening.
followup-crm-evening.service: Consumed 2.338s CPU time.
```

## Доступ к GitHub
- папка кода: есть
- адреса репозитория у папок разные
