#!/usr/bin/env bash
# Раз в сутки: код с сервера -> GitHub (резервная копия). Главная копия — на сервере.
# Никогда не попадают: .env, secrets/, data/ (переписки, телефоны, привязка WhatsApp), .venv, node_modules.
set -uo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"
notify() { .venv/bin/python -c "import sys; from fu import tg; tg.system(sys.argv[1])" "$1" 2>/dev/null || true; }
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
git add -A
BAD="$(git diff --cached --name-only | grep -E '(^|/)\.env$|^secrets/|^data/|\.pem$|\.key$|google-sa.*\.json$|(^|/)auth/|creds\.json$' || true)"
if [ -n "$BAD" ]; then
  git reset -q
  notify "⛔ Резервная копия НЕ отправлена: в неё попали секретные файлы ($(echo "$BAD" | head -3 | tr '\n' ' ')). Проверь .gitignore."
  exit 1
fi
if ! git diff --cached --quiet; then
  git -c user.name="followup-vps" -c user.email="followup-vps@localhost" commit -q -m "Daily backup $(date '+%Y-%m-%d')"
fi
git fetch -q origin "$BRANCH" 2>/dev/null || { notify "⚠️ Резервная копия: GitHub недоступен, попробую завтра."; exit 0; }
if ! git merge-base --is-ancestor "origin/$BRANCH" HEAD; then
  # на GitHub есть коммиты, которых нет на сервере — объединяем, ничего не затирая
  git -c user.name="followup-vps" -c user.email="followup-vps@localhost" merge -q --no-edit "origin/$BRANCH" \
    || { git merge --abort 2>/dev/null; notify "⚠️ Резервная копия: конфликт с GitHub, нужен ручной разбор (git status)."; exit 1; }
fi
[ "$(git rev-parse HEAD)" = "$(git rev-parse "origin/$BRANCH")" ] && exit 0
if git push -q origin "$BRANCH" 2>/tmp/fu-backup-push.err; then
  notify "backup: pushed $(git rev-parse --short HEAD)"
else
  notify "backup: push failed: $(tail -2 /tmp/fu-backup-push.err | tr '\n' ' ' | cut -c1-300)"
fi
