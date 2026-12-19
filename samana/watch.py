"""SAMANA group watcher (bot AIDA GROUPS, group "SAMANA Projects | Aida").

Runs nonstop on the VPS (followup-samana.service):
  - deletes "X joined / X added Y / X left" service messages in the group right away;
  - sends Aida a Telegram DM as soon as someone leaves.
Standard library only. Token: FU_SAMANA_BOT_TOKEN in .env (delivered sealed, see fu/sealed.py).
Until the token is there the service just waits, so it never crash-loops."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHAT = -1005689242193        # SAMANA Projects | Aida (t.me/samanadeveloper)
REPORT_TO = 6127058273       # Aida's Telegram user id


def token() -> str:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("FU_SAMANA_BOT_TOKEN="):
                return line.split("=", 1)[1].strip()
    return ""


def api(tok: str, method: str, http_timeout: int = 70, **p) -> dict:
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/{method}", data=json.dumps(p).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=http_timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except Exception:
            return {"ok": False, "error_code": e.code, "description": str(e.reason)}
    except Exception as e:  # network
        return {"ok": False, "error_code": "network", "description": str(e)}


def who(u: dict) -> str:
    name = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x)
    return name + (f" (@{u['username']})" if u.get("username") else "") + f" · id {u['id']}"


def handle(tok: str, m: dict) -> None:
    if (m.get("chat") or {}).get("id") != CHAT:
        return
    if not (m.get("new_chat_members") or m.get("left_chat_member")):
        return
    api(tok, "deleteMessage", http_timeout=30, chat_id=CHAT, message_id=m["message_id"])
    lm = m.get("left_chat_member")
    if lm and not lm.get("is_bot"):
        by = m.get("from") or {}
        how = "left the group" if by.get("id") == lm.get("id") else f"was removed by {by.get('first_name', 'an admin')}"
        api(tok, "sendMessage", http_timeout=30, chat_id=REPORT_TO,
            text=f"👋 SAMANA Projects | Aida\n{who(lm)} {how}.")


def main() -> None:
    offset = None
    while True:
        tok = token()
        if not tok:
            time.sleep(300)
            continue
        params = {"timeout": 50, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        r = api(tok, "getUpdates", http_timeout=70, **params)
        if not r.get("ok"):
            # 409 = another process polls this bot (e.g. an old job); 401 = token revoked
            time.sleep(30 if r.get("error_code") in (409, "network") else 120)
            continue
        for u in r.get("result", []):
            offset = u["update_id"] + 1
            if u.get("message"):
                try:
                    handle(tok, u["message"])
                except Exception:
                    pass


if __name__ == "__main__":
    main()
