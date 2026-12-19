#!/usr/bin/env bash
# Раз в 15 минут: отчёт о состоянии (без персональных данных) в ветку vps-status — его читает Claude из облака.
set -uo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
STATUS_DIR="$DIR/../followup-status"
URL="$(git -C "$DIR" remote get-url origin)"
if [ ! -d "$STATUS_DIR/.git" ]; then
  git init -q "$STATUS_DIR" && git -C "$STATUS_DIR" remote add origin "$URL"
  git -C "$STATUS_DIR" checkout -q --orphan vps-status
fi
cd "$DIR" && .venv/bin/python -m fu status > "$STATUS_DIR/status.md" || exit 0
{ echo; echo "## Доступ к GitHub"
  git -C "$DIR" ls-remote -q --heads origin >/dev/null 2>&1 && echo "- папка кода: есть" || echo "- папка кода: НЕТ (обновления идут запасным путём через папку отчёта)"
  [ "$(git -C "$DIR" remote get-url origin | sed 's#//[^@/]*@#//#')" = "$(git -C "$STATUS_DIR" remote get-url origin | sed 's#//[^@/]*@#//#')" ] \
    && echo "- адреса репозитория у папок одинаковые" || echo "- адреса репозитория у папок разные"
} >> "$STATUS_DIR/status.md" 2>/dev/null
.venv/bin/python -m fu inbox-key > "$STATUS_DIR/inbox_pub.pem" 2>/dev/null || rm -f "$STATUS_DIR/inbox_pub.pem"
cd "$STATUS_DIR"
git add status.md inbox_pub.pem 2>/dev/null || git add status.md
git -c user.name="followup-vps" -c user.email="followup-vps@localhost" commit -q --amend -m "VPS status" 2>/dev/null \
  || git -c user.name="followup-vps" -c user.email="followup-vps@localhost" commit -q -m "VPS status"
if ! git push -q -f origin vps-status 2>/tmp/fu-report.err; then
  F="$DIR/data/.alert-report"; mkdir -p "$DIR/data"
  if [ ! -f "$F" ] || [ $(( $(date +%s) - $(stat -c %Y "$F") )) -gt 21600 ]; then
    touch "$F"
    cd "$DIR" && .venv/bin/python -c "import sys; from fu import tg; tg.system(sys.argv[1])" \
      "⚠️ Отчёт о состоянии не уходит в GitHub ($(tail -1 /tmp/fu-report.err | cut -c1-150)). Нужен доступ git на запись для фоновых служб." || true
  fi
fi
