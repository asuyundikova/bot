#!/usr/bin/env bash
# Раз в 5 минут: если в ветке на GitHub новый код — скачать, переустановить, перезапустить, сообщить в Telegram.
set -uo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
notify() { .venv/bin/python - "$1" <<'PY' 2>/dev/null || true
import sys
from fu import tg
tg.send(sys.argv[1])
PY
}
git fetch -q origin "$BRANCH" || exit 0
LOCAL="$(git rev-parse HEAD)"; REMOTE="$(git rev-parse "origin/$BRANCH")"
[ "$LOCAL" = "$REMOTE" ] && exit 0
if ! git merge --ff-only -q "origin/$BRANCH" 2>/tmp/fu-deploy.err; then
  notify "⚠️ Автообновление не прошло: на сервере есть свои изменения кода. Попроси агента на VPS закоммитить и запушить их (git status), дальше обновится само."
  exit 1
fi
CHANGED="$(git diff --name-only "$LOCAL" HEAD)"
INSTALL_QUIET=1 bash deploy/install.sh >/tmp/fu-deploy.log 2>&1
RC=$?
SUBJ="$(git log -1 --format=%s)"
if [ $RC -eq 0 ]; then
  notify "🔄 Обновлено до $(git rev-parse --short HEAD): $SUBJ"
else
  notify "❌ Обновление $(git rev-parse --short HEAD) установилось с ошибкой — смотри /tmp/fu-deploy.log. Откатиться: git reset --hard $LOCAL"
fi
