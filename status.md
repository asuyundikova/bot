# Состояние VPS — 2026-12-05 17:26 (время сервера)

Версия кода: `4a28970 Merge remote-tracking branch 'origin/claude/lucid-allen-f2j9fz' into claude/lucid-allen-f2j9fz`

| служба | состояние | | |
|---|---|---|---|
| followup-bot.service | enabled / active (running) | result: success | |
| followup-wa.service | enabled / active (running) | result: success | |
| followup-news.timer | enabled / active | последний: Sat 2026-12-05 03:10:16 UTC | следующий: Sun 2026-12-06 03:10:00 UTC |
| followup-queue.timer | enabled / active | последний: Sat 2026-12-05 05:40:16 UTC | следующий: Sun 2026-12-06 05:40:00 UTC |
| followup-crm-sync.timer | enabled / active | последний: Sat 2026-12-05 03:30:06 UTC | следующий: Sun 2026-12-06 03:30:00 UTC |
| followup-crm-watch.timer | enabled / active | последний: Sat 2026-12-05 17:20:06 UTC | следующий: Sat 2026-12-05 17:40:00 UTC |
| followup-crm-evening.timer | enabled / active | последний: Sat 2026-12-05 15:30:06 UTC | следующий: Sun 2026-12-06 15:30:00 UTC |
| followup-autodeploy.timer | enabled / active | последний: Sat 2026-12-05 17:23:05 UTC | следующий: — |
| followup-report.timer | enabled / active | последний: Sat 2026-12-05 17:26:26 UTC | следующий: — |

## Настройки (без значений секретов)
- CRM: вкл, префикс `mcp__claude_ai_westcore__`
- WhatsApp-мост: вкл, отправка: вкл
- Помощник: auto, модель sonnet, Reelly: `mcp__reelly`
- Google-таблица: нет (CSV); Telegram owner: задан

## Счётчики
- контактов: 270 (active 268, excluded 2)
- новостей в базе: 248
- карточек follow-up: {'expired': 30, 'pending': 5}
- WhatsApp: close 428 с 2026-12-05 17:22, чатов 129, история загружена
  - ошибка: Connection Terminated; дошло до кода/QR: False; вариант: Mac OS/Desktop; версия WA: 2.3000.1056685290

## Предупреждения и ошибки за 2 часа (номера, почта и тексты скрыты)
```
нет
```

## Служебный журнал (последние 40 записей)
```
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
<num>:18 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:18 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:23 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
<num>:23 backup: push failed: fatal: could not read Username for 'https://github.com': No such device or address 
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
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
connection closed: code=428 registered=true qr_seen=false browser=Mac OS/Desktop/14.4.1 Connection Terminated
```
