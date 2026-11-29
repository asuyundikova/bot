# Состояние VPS — 2026-12-26 23:41 (время сервера)

Версия кода: `800e8ae Merge remote-tracking branch 'origin/claude/lucid-allen-f2j9fz' into claude/lucid-allen-f2j9fz`

| служба | состояние | | |
|---|---|---|---|
| followup-bot.service | enabled / active (running) | result: success | |
| followup-wa.service | enabled / active (running) | result: success | |
| followup-wa2.service | enabled / inactive (dead) | result: success | |
| followup-news.timer | enabled / active | последний: Sat 2026-12-26 03:10:00 UTC | следующий: Sun 2026-12-27 03:10:00 UTC |
| followup-queue.timer | enabled / active | последний: Sat 2026-12-26 05:40:16 UTC | следующий: Sun 2026-12-27 05:40:00 UTC |
| followup-crm-sync.timer | enabled / active | последний: Sat 2026-12-26 03:30:03 UTC | следующий: Sun 2026-12-27 03:30:00 UTC |
| followup-crm-watch.timer | enabled / active | последний: Sat 2026-12-26 18:40:16 UTC | следующий: Sun 2026-12-27 04:00:00 UTC |
| followup-crm-evening.timer | enabled / active | последний: Sat 2026-12-26 15:30:06 UTC | следующий: Sun 2026-12-27 15:30:00 UTC |
| followup-autodeploy.timer | enabled / active | последний: Sat 2026-12-26 23:38:48 UTC | следующий: — |
| followup-report.timer | enabled / active | последний: Sat 2026-12-26 23:41:16 UTC | следующий: — |

## Настройки (без значений секретов)
- CRM: вкл, префикс `mcp__claude_ai_westcore__`
- WhatsApp-мост: вкл, отправка: вкл
- Помощник: auto, модель sonnet, Reelly: `mcp__reelly`
- Бот Aida Leads (карточки клиентов): подключён
- Google-таблица: нет (CSV); Telegram owner: задан

## Счётчики
- контактов: 303 (active 301, excluded 2)
- новостей в базе: 531
- карточек follow-up: {'expired': 135, 'pending': 5}
- WhatsApp: open  с 2026-12-26 23:28, чатов 212, история загружена
- Список агентств (в группе / была в OBG / нет): {'in': 62, 'none': 9580, 'obg': 158}
- Обучение: идёт, старт 2026-12-25, неделя 1, урок в 08:15, последние события: {'morning': '2026-12-26', 'plan': '2026-12-26', 'evening': '2026-12-26'}
- Группы WhatsApp, где состоит номер: 499; возврат в группы: {'card': 90, 'replied': 1, 'sent': 9, 'skipped': 8, 'todo': 96} (joined = уже в группе)
- WhatsApp, второй номер: close 401 с 2026-12-19 13:01; ошибка: Connection Failure

## Предупреждения и ошибки за 2 часа (номера, почта и тексты скрыты)
```
нет
```

## Служебный журнал (последние 40 записей)
```
<num>:08 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:13 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:13 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:18 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:18 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:23 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:23 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:28 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:28 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:33 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:33 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:38 wa: ✅ WhatsApp подключён. Читаю личные чаты; отправляю только то, что ты подтвердишь в боте.
<num>:38 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:38 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:43 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:43 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:48 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:48 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:53 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:53 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:58 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:58 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:03 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:03 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:08 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:08 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:13 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:13 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:15 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:18 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:18 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:23 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:23 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:28 wa: ✅ WhatsApp подключён. Читаю личные чаты; отправляю только то, что ты подтвердишь в боте.
<num>:28 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:28 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:33 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:33 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:38 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:38 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
```

### followup-wa: последние строки
```
{"level":50,"time":<num>,"pid":964848,"hostname":"srv2211478","reasonNode":{"tag":"ack","attrs":{"class":"status","type":"media","id":"A52B590BA2724D3DB5DB8F49D5787D84"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"A52B590BA2724D3DB5DB8F49D5787D84"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
{"level":50,"time":<num>,"pid":964848,"hostname":"srv2211478","error":{"name":"MessageCounterError"},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":964848,"hostname":"srv2211478","error":{},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":964848,"hostname":"srv2211478","error":{"name":"MessageCounterError"},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":964848,"hostname":"srv2211478","error":{},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":964848,"hostname":"srv2211478","error":{},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":964848,"hostname":"srv2211478","error":{},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":964848,"hostname":"srv2211478","error":{},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":964848,"hostname":"srv2211478","error":{},"msg":"transaction failed, rolling back"}
```

### followup-crm-watch.service: exit-code
```
File "/opt/followup/fu/__main__.py", line 105, in main
fu.crm.CRMError: mcp__claude_ai_westcore__list_my_leads: нет результата — коннектор CRM не подключён к Claude Code на сервере?
followup-crm-watch.service: Main process exited, code=exited, status=1/FAILURE
followup-crm-watch.service: Failed with result 'exit-code'.
Failed to start followup-crm-watch.service - Follow-up: crm-watch.
followup-crm-watch.service: Consumed 2.056s CPU time.
```

### followup-crm-evening.service: exit-code
```
File "/opt/followup/fu/__main__.py", line 107, in main
fu.crm.CRMError: mcp__claude_ai_westcore__list_my_leads: нет результата — коннектор CRM не подключён к Claude Code на сервере?
followup-crm-evening.service: Main process exited, code=exited, status=1/FAILURE
followup-crm-evening.service: Failed with result 'exit-code'.
Failed to start followup-crm-evening.service - Follow-up: crm-evening.
followup-crm-evening.service: Consumed 2.122s CPU time.
```

## Доступ к GitHub
- папка кода: есть
- адреса репозитория у папок разные
