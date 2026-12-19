#!/usr/bin/env bash
# Раз в 5 минут: если в ветке на GitHub новый код — скачать, переустановить, перезапустить, сообщить в Telegram.
set -uo pipefail
DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"
# Код приходит из облачной сессии через GitHub; правки, сделанные на сервере, уходят в GitHub ночью (backup.sh).
# Выключить автообновление: FU_AUTODEPLOY=0 в .env.
grep -q '^FU_AUTODEPLOY=0' .env 2>/dev/null && exit 0
# правки прямо на сервере: сначала отправить их в GitHub, потом забирать новое (иначе ff-only упрётся)
if ! git diff --quiet || ! git diff --cached --quiet || [ -n "$(git log "origin/$(git rev-parse --abbrev-ref HEAD)..HEAD" --oneline 2>/dev/null)" ]; then
  bash deploy/backup.sh >/dev/null 2>&1 || true
fi
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
notify() {  # служебное — в журнал сервера (отчёт), не в чат Аиды
  .venv/bin/python -c "import sys; from fu import tg; tg.system(sys.argv[1])" "$1" 2>/dev/null || true; }
# не чаще раза в 6 часов про одну и ту же поломку
alert_once() { local f="$DIR/data/.alert-$1"; mkdir -p "$DIR/data"
  if [ ! -f "$f" ] || [ $(( $(date +%s) - $(stat -c %Y "$f") )) -gt 21600 ]; then touch "$f"; notify "$2"; fi; }
unseal() {  # зашифрованные настройки из deploy/sealed.txt (расшифровать может только этот сервер)
  if [ "$(.venv/bin/python -m fu unseal 2>/dev/null | tail -1)" = "changed" ]; then
    systemctl restart followup-bot 2>/dev/null || sudo -n systemctl restart followup-bot 2>/dev/null || true
  fi
}
run_requests() {  # deploy/run-now.txt: «<id> <задачи...>» — выполняется один раз на каждый id
  unseal
  [ -f deploy/run-now.txt ] || return 0
  local line id jobs done="$DIR/data/.run-now.done"
  line="$(grep -v '^#' deploy/run-now.txt | grep -v '^[[:space:]]*$' | tail -1)"; [ -n "$line" ] || return 0
  id="${line%% *}"; jobs="${line#* }"
  grep -qx "$id" "$done" 2>/dev/null && return 0
  echo "$id" >> "$done"
  # отдельной службой: долгие задачи (база знаний — часы) не обрываются вместе с автообновлением
  systemd-run --quiet --collect --unit "fu-run-$(echo "$id" | tr -c 'a-zA-Z0-9-' '-' | cut -c1-40)" \
    --working-directory="$DIR" --setenv=HOME="$HOME" --setenv=PATH="$PATH" \
    "$DIR/.venv/bin/python" -m fu jobs $jobs >/tmp/fu-run-now.log 2>&1 \
    || .venv/bin/python -m fu jobs $jobs >>/tmp/fu-run-now.log 2>&1 || true
}
# Запасной путь: если у этой папки нет доступа к GitHub (приватный репозиторий), а у папки отчёта он есть —
# скачиваем код через неё.
fetch_code() {
  git fetch -q origin "$BRANCH" 2>/tmp/fu-fetch.err && return 0
  local S="$DIR/../followup-status"
  [ -d "$S/.git" ] || return 1
  git -C "$S" fetch -q origin "+$BRANCH:refs/heads/_code" 2>>/tmp/fu-fetch.err || return 1
  git fetch -q "$S" "+refs/heads/_code:refs/remotes/origin/$BRANCH" 2>>/tmp/fu-fetch.err
}
if ! fetch_code; then
  alert_once fetch "⚠️ Автообновление: не могу скачать код с GitHub ($(tail -1 /tmp/fu-fetch.err | cut -c1-150)). Попроси агента на VPS настроить доступ git для фоновых служб."
  exit 0
fi
LOCAL="$(git rev-parse HEAD)"; REMOTE="$(git rev-parse "origin/$BRANCH")"
# какой коммит реально установлен (службы, зависимости). Код мог прийти и через merge в backup.sh — тогда
# HEAD уже новый, а установка не запускалась: сверяемся с отметкой, а не только с GitHub.
MARK="$DIR/data/.installed-commit"; mkdir -p "$DIR/data"
INSTALLED="$(cat "$MARK" 2>/dev/null || true)"
if [ "$LOCAL" = "$REMOTE" ] || git merge-base --is-ancestor "$REMOTE" "$LOCAL"; then
  if [ "$INSTALLED" = "$LOCAL" ]; then
    [ "$LOCAL" = "$REMOTE" ] || bash deploy/backup.sh >/dev/null 2>&1 || true
    run_requests
    exit 0
  fi
elif ! git merge --ff-only -q "origin/$BRANCH" 2>/tmp/fu-deploy.err; then
  # правки на сервере конфликтуют с GitHub: не застреваем — сохраняем их в отдельную ветку и берём версию из GitHub
  SAVE="server-edits-$(date +%Y%m%d-%H%M)"
  git add -A 2>/dev/null
  BAD="$(git diff --cached --name-only | grep -E '(^|/)\.env$|^secrets/|^data/' || true)"
  [ -z "$BAD" ] && git -c user.name="followup-vps" -c user.email="followup-vps@localhost" commit -q -m "Server edits before reset" 2>/dev/null
  git branch -q "$SAVE" HEAD
  git push -q origin "$SAVE" 2>/dev/null && WHERE="в ветке $SAVE на GitHub" || WHERE="в локальной ветке $SAVE на сервере"
  git reset -q --hard "origin/$BRANCH"
  CHANGED="$(git diff --name-only "$LOCAL" HEAD)"
  alert_once conflict "⚠️ Правки кода, сделанные прямо на сервере, конфликтовали с GitHub. Я их сохранила $WHERE и поставила версию из GitHub — обновление продолжается."
fi
BASE="${INSTALLED:-$LOCAL}"; git cat-file -e "$BASE" 2>/dev/null || BASE="$LOCAL"
CHANGED="$(git diff --name-only "$BASE" HEAD)"
WA_RESTART=0; echo "$CHANGED" | grep -q '^wa/' && WA_RESTART=1
WA_RESTART=$WA_RESTART INSTALL_QUIET=1 bash deploy/install.sh >/tmp/fu-deploy.log 2>&1
RC=$?
SUBJ="$(git log -1 --format=%s)"
if [ $RC -eq 0 ]; then
  git rev-parse HEAD > "$MARK"
  notify "🔄 Обновлено до $(git rev-parse --short HEAD): $SUBJ"
  run_requests
else
  notify "❌ Обновление $(git rev-parse --short HEAD) установилось с ошибкой — смотри /tmp/fu-deploy.log. Откатиться: git reset --hard $LOCAL"
fi
