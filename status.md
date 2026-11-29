# Состояние VPS — 2026-12-12 13:41 (время сервера)

Версия кода: `5548c5e Merge remote-tracking branch 'origin/claude/lucid-allen-f2j9fz' into claude/lucid-allen-f2j9fz`

| служба | состояние | | |
|---|---|---|---|
| followup-bot.service | enabled / active (running) | result: success | |
| followup-wa.service | enabled / inactive (dead) | result: success | |
| followup-news.timer | enabled / active | последний: Sat 2026-12-12 03:10:12 UTC | следующий: Sun 2026-12-13 03:10:00 UTC |
| followup-queue.timer | enabled / active | последний: Sat 2026-12-12 05:40:16 UTC | следующий: Sun 2026-12-13 05:40:00 UTC |
| followup-crm-sync.timer | enabled / active | последний: Sat 2026-12-12 03:30:16 UTC | следующий: Sun 2026-12-13 03:30:00 UTC |
| followup-crm-watch.timer | enabled / active | последний: Sat 2026-12-12 13:40:16 UTC | следующий: Sat 2026-12-12 14:00:00 UTC |
| followup-crm-evening.timer | enabled / active | последний: Fri 2026-12-11 15:30:16 UTC | следующий: Sat 2026-12-12 15:30:00 UTC |
| followup-autodeploy.timer | enabled / active | последний: Sat 2026-12-12 13:37:21 UTC | следующий: — |
| followup-report.timer | enabled / active | последний: Sat 2026-12-12 13:41:34 UTC | следующий: — |

## Настройки (без значений секретов)
- CRM: вкл, префикс `mcp__claude_ai_westcore__`
- WhatsApp-мост: вкл, отправка: вкл
- Помощник: auto, модель sonnet, Reelly: `mcp__reelly`
- Бот Aida Leads (карточки клиентов): подключён
- Google-таблица: нет (CSV); Telegram owner: задан

## Счётчики
- контактов: 279 (active 277, excluded 2)
- новостей в базе: 350
- карточек follow-up: {'expired': 65, 'pending': 5}
- WhatsApp: close 401 с 2026-12-08 04:27, чатов 129, история загружена
  - ошибка: Connection Failure; дошло до кода/QR: False; вариант: Mac OS/Chrome; версия WA: 2.3000.1057818331

## Предупреждения и ошибки за 2 часа (номера, почта и тексты скрыты)
```
нет
```

## Служебный журнал (последние 40 записей)
```
<num>:01 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:01 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:06 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:06 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:11 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:11 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:16 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:16 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:21 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:21 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:26 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:27 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:32 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:32 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:37 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:37 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:42 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:42 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:47 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:47 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:52 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:52 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:57 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:57 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:02 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:02 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:07 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:07 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:12 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:12 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:17 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:17 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:22 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:22 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:27 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:27 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:32 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:32 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:37 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:37 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
```

### followup-wa: последние строки
```
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
Stopping followup-wa.service - Follow-up: read-only WhatsApp bridge (linked device)...
followup-wa.service: Deactivated successfully.
Stopped followup-wa.service - Follow-up: read-only WhatsApp bridge (linked device).
followup-wa.service: Consumed 1min 9.795s CPU time, 86.3M memory peak, 0B memory swap peak.
Started followup-wa.service - Follow-up: read-only WhatsApp bridge (linked device).
WA web version 2.3000.<num>
connection closed: code=428 registered=false qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=408 registered=false qr_seen=true browser=Ubuntu/Chrome/22.04.4 QR refs attempts ended
connection closed: code=401 registered=false qr_seen=false browser=Mac OS/Chrome/14.4.1 Connection Failure
followup-wa.service: Deactivated successfully.
followup-wa.service: Consumed 1.553s CPU time.
```
