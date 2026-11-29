# Состояние VPS — 2026-12-19 12:06 (время сервера)

Версия кода: `5f50b0e Merge remote-tracking branch 'origin/claude/lucid-allen-f2j9fz' into claude/lucid-allen-f2j9fz`

| служба | состояние | | |
|---|---|---|---|
| followup-bot.service | enabled / active (running) | result: success | |
| followup-wa.service | enabled / active (running) | result: success | |
| followup-wa2.service | enabled / inactive (dead) | result: success | |
| followup-news.timer | enabled / active | последний: Sat 2026-12-19 03:10:16 UTC | следующий: Sun 2026-12-20 03:10:00 UTC |
| followup-queue.timer | enabled / active | последний: Sat 2026-12-19 05:40:06 UTC | следующий: Sun 2026-12-20 05:40:00 UTC |
| followup-crm-sync.timer | enabled / active | последний: Sat 2026-12-19 03:30:16 UTC | следующий: Sun 2026-12-20 03:30:00 UTC |
| followup-crm-watch.timer | enabled / active | последний: Sat 2026-12-19 12:00:16 UTC | следующий: Sat 2026-12-19 12:20:00 UTC |
| followup-crm-evening.timer | enabled / active | последний: Fri 2026-12-18 15:30:07 UTC | следующий: Sat 2026-12-19 15:30:00 UTC |
| followup-autodeploy.timer | enabled / active | последний: Sat 2026-12-19 12:05:00 UTC | следующий: — |
| followup-report.timer | enabled / active | последний: Sat 2026-12-19 12:06:41 UTC | следующий: — |

## Настройки (без значений секретов)
- CRM: вкл, префикс `mcp__claude_ai_westcore__`
- WhatsApp-мост: вкл, отправка: вкл
- Помощник: auto, модель sonnet, Reelly: `mcp__reelly`
- Бот Aida Leads (карточки клиентов): подключён
- Google-таблица: нет (CSV); Telegram owner: задан

## Счётчики
- контактов: 292 (active 290, excluded 2)
- новостей в базе: 443
- карточек follow-up: {'expired': 100, 'pending': 5}
- WhatsApp: open  с 2026-12-19 11:33, чатов 201, история загружена
- Список агентств (в группе / была в OBG / нет): не загружен
- Группы WhatsApp, где состоит номер: 532; возврат в группы: {'card': 58, 'joined': 42, 'replied': 1, 'sent': 8, 'skipped': 8, 'todo': 87} (joined = уже в группе)
- WhatsApp, второй номер: close 401 с 2026-12-19 10:19; ошибка: Connection Failure

## Предупреждения и ошибки за 2 часа (номера, почта и тексты скрыты)
```
нет
```

## Служебный журнал (последние 40 записей)
```
<num>:34 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:34 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:39 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:39 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:43 wa: ✅ WhatsApp подключён. Читаю личные чаты; отправляю только то, что ты подтвердишь в боте.
<num>:44 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:44 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:49 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:49 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:54 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:54 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:59 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:59 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:04 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:04 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:09 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:09 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:14 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:14 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:19 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:19 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:24 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:24 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:29 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:29 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:33 wa: ✅ WhatsApp подключён. Читаю личные чаты; отправляю только то, что ты подтвердишь в боте.
<num>:34 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:34 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:39 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:39 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:44 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:44 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:49 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:49 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:54 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:54 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:59 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:59 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:05 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:05 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
```

### followup-wa: последние строки
```
rs":{"class":"status","type":"media","id":"AC536F8389A8A4562727B7BB<num>"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"AC536F8389A8A4562727B7BB<num>"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
{"level":50,"time":<num>,"pid":754642,"hostname":"srv2211478","reasonNode":{"tag":"ack","attrs":{"class":"status","type":"media","id":"A585140C322D1D7F5AF<num>E7CB"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"A585140C322D1D7F5AF<num>E7CB"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
{"level":50,"time":<num>,"pid":754642,"hostname":"srv2211478","reasonNode":{"tag":"ack","attrs":{"class":"status","type":"media","id":"2AC87FFC084E4CD3A4E<num>C4E69"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"2AC87FFC084E4CD3A4E<num>C4E69"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
{"level":50,"time":<num>,"pid":754642,"hostname":"srv2211478","error":{"name":"MessageCounterError"},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":754642,"hostname":"srv2211478","error":{},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":754642,"hostname":"srv2211478","error":{"name":"MessageCounterError"},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":754642,"hostname":"srv2211478","error":{},"msg":"transaction failed, rolling back"}
{"level":40,"time":<num>,"pid":754642,"hostname":"srv2211478","msg":"USync fetch yielded no results for pending PNs"}
{"level":50,"time":<num>,"pid":754642,"hostname":"srv2211478","error":{},"msg":"transaction failed, rolling back"}
{"level":50,"time":<num>,"pid":754642,"hostname":"srv2211478","reasonNode":{"tag":"ack","attrs":{"class":"status","type":"media","id":"A5A9CD16FE38AA8E24D4A5A326C6A8A4"}},"fullErrorNode":{"tag":"stream:error","attrs":{},"content":[{"tag":"ack","attrs":{"class":"status","type":"media","id":"A5A9CD16FE38AA8E24D4A5A326C6A8A4"}}]},"msg":"stream errored out"}
connection closed: code=500 registered=true qr_seen=false browser=Ubuntu/Chrome/22.04.4 Stream Errored (ack)
```

## Доступ к GitHub
- папка кода: есть
- адреса репозитория у папок разные
