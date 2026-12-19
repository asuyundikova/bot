#!/usr/bin/env bash
# Установка на VPS: bash deploy/install.sh  (из папки репозитория, от пользователя, под которым залогинен Claude Code)
set -euo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"
RUN_USER="$(id -un)"
RUN_HOME="$HOME"
CLAUDE_PATH="$(command -v claude || true)"
[ -n "$CLAUDE_PATH" ] || { echo "❌ claude не найден в PATH — сначала установи и залогинь Claude Code"; exit 1; }
PATH_VALUE="$(dirname "$CLAUDE_PATH"):/usr/local/bin:/usr/bin:/bin"

command -v python3 >/dev/null || { echo "❌ нужен python3"; exit 1; }
python3 -m venv .venv 2>/dev/null || { sudo apt-get update && sudo apt-get install -y python3-venv && python3 -m venv .venv; }
# голос для уроков (роботизированный синтезатор); без него уроки приходят текстом
command -v espeak-ng >/dev/null || { (sudo -n apt-get install -y -q espeak-ng || apt-get install -y -q espeak-ng) >/dev/null 2>&1 \
  || echo "espeak-ng не установился — уроки будут только текстом"; }
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
mkdir -p data secrets && chmod 700 secrets
[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "⚠️  создан .env — заполни его и запусти скрипт ещё раз"; exit 0; }

SUDO=""; [ "$(id -u)" -eq 0 ] || SUDO="sudo"

# WhatsApp-мост (Node 20+), только если включён в .env
WA_ENABLED="$(grep -E '^FU_WA_ENABLED=' .env | cut -d= -f2 || true)"
if [ "$WA_ENABLED" = "1" ]; then
  if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 20 ]; then
    echo "ставлю Node.js 22"; curl -fsSL https://deb.nodesource.com/setup_22.x | $SUDO bash - && $SUDO apt-get install -y nodejs
  fi
  (cd wa && npm ci --omit=dev --silent)
  PATH_VALUE="$(dirname "$(command -v node)"):$PATH_VALUE"
fi
for f in deploy/*.service deploy/*.timer; do
  sed -e "s#__DIR__#$DIR#g" -e "s#__USER__#$RUN_USER#g" -e "s#__HOME__#$RUN_HOME#g" -e "s#__PATH__#$PATH_VALUE#g" \
    "$f" | $SUDO tee "/etc/systemd/system/$(basename "$f")" >/dev/null
done
$SUDO systemctl daemon-reload
TIMERS=$(cd deploy && ls followup-*.timer)
$SUDO systemctl enable --now followup-bot.service followup-samana.service $TIMERS
WA_PHONE2="$(grep -E '^FU_WA_PHONE2=' .env | cut -d= -f2 || true)"
if [ "$WA_ENABLED" = "1" ] && [ -n "$WA_PHONE2" ]; then  # второй номер
  $SUDO systemctl enable followup-wa2.service
  if [ "${WA_RESTART:-0}" = "1" ] || ! systemctl is-active --quiet followup-wa2.service; then
    $SUDO systemctl restart followup-wa2.service
  fi
fi
if [ "$WA_ENABLED" = "1" ]; then
  $SUDO systemctl enable followup-wa.service
  # перезапуск рвёт сессию WhatsApp — только если мост не работает или поменялся его код (WA_RESTART=1)
  if [ "${WA_RESTART:-0}" = "1" ] || ! systemctl is-active --quiet followup-wa.service; then
    $SUDO systemctl restart followup-wa.service
    echo "WhatsApp-мост перезапущен"
  fi
fi
$SUDO systemctl restart followup-bot.service
$SUDO systemctl restart followup-samana.service || true
if [ "${INSTALL_QUIET:-0}" != "1" ]; then
  echo "✅ установлено. Проверка:"
  .venv/bin/python -m fu check || true
  systemctl list-timers 'followup-*' --no-pager || true
fi
