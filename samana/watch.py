"""SAMANA group watcher (bot AIDA GROUPS, group "SAMANA Projects | Aida").

Runs nonstop on the VPS (followup-samana.service):
  - deletes "X joined / X added Y / X left" service messages in the group right away;
  - sends Aida a Telegram DM as soon as someone leaves;
  - bans members who left by themselves (Aida asked: never re-add people who left);
  - files Aida sends the bot -> pinned in her chat; availability PDFs get published, other files (e.g. REIDIN reports)
    are only collected for drafts;
  - videos Aida sends the bot -> short acknowledgement (the cloud session copies them into the group).
Standard library only. Token: FU_SAMANA_BOT_TOKEN in .env (delivered sealed, see fu/sealed.py).
Until the token is there the service just waits, so it never crash-loops."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:                      # OBG availability drafts for the agencies' OBG groups (see obg_avail.py)
    import obg_avail
except Exception:         # the watcher must keep running even if that module breaks
    obg_avail = None
try:                      # OBG projects group with a topic per project (see obg_topics.py)
    import obg_topics
except Exception:
    obg_topics = None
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


def is_pdf(m: dict) -> bool:
    d = m.get("document") or {}
    return d.get("mime_type") == "application/pdf" or (d.get("file_name") or "").lower().endswith(".pdf")


def is_video(m: dict) -> bool:
    return bool(m.get("video")) or ((m.get("document") or {}).get("mime_type") or "").startswith("video/")


def handle_dm(tok: str, m: dict) -> None:
    if (m.get("document") and not is_video(m)) or m.get("photo"):
        # every file is pinned = "waiting for the cloud job"; the job takes pins one by one and unpins them
        api(tok, "pinChatMessage", http_timeout=30, chat_id=REPORT_TO, message_id=m["message_id"], disable_notification=True)
        name = ((m.get("document") or {}).get("file_name") or "").lower()
        if is_pdf(m) and any(w in name for w in ("inventory", "availability", "availabilty", "stock")):
            text = "📥 Got the availability file. It will be posted to the group shortly."
        else:
            text = ("📄 Got the file. It is not an availability list, so nothing goes to the group. "
                    "Claude will prepare a draft from it and show it to you first.")
        api(tok, "sendMessage", http_timeout=30, chat_id=REPORT_TO, reply_to_message_id=m["message_id"], text=text)
    elif is_video(m):
        api(tok, "sendMessage", http_timeout=30, chat_id=REPORT_TO, reply_to_message_id=m["message_id"],
            text=f"🎬 Got the video (#{m['message_id']}). Tell Claude which topic it is for, and it will be added to the group.")


def handle(tok: str, m: dict) -> None:
    if (m.get("chat") or {}).get("id") == REPORT_TO:
        handle_dm(tok, m)
        return
    if (m.get("chat") or {}).get("id") != CHAT:
        return
    if not (m.get("new_chat_members") or m.get("left_chat_member")):
        return
    api(tok, "deleteMessage", http_timeout=30, chat_id=CHAT, message_id=m["message_id"])
    lm = m.get("left_chat_member")
    if lm and not lm.get("is_bot"):
        by = m.get("from") or {}
        how = "left the group" if by.get("id") == lm.get("id") else f"was removed by {by.get('first_name', 'an admin')}"
        if by.get("id") == lm.get("id"):   # left by themselves -> ban, so Aida never re-adds them
            res = api(tok, "banChatMember", http_timeout=30, chat_id=CHAT, user_id=lm["id"])
            if res.get("ok"):
                how += " — banned (to let them back: group → Edit → Removed users → unban)"
        api(tok, "sendMessage", http_timeout=30, chat_id=REPORT_TO,
            text=f"👋 SAMANA Projects | Aida\n{who(lm)} {how}.")


def main() -> None:
    offset = None
    while True:
        tok = token()
        if not tok:
            time.sleep(300)
            continue
        params = {"timeout": 50, "allowed_updates": ["message", "my_chat_member", "callback_query"]}
        if offset is not None:
            params["offset"] = offset
        r = api(tok, "getUpdates", http_timeout=70, **params)
        if not r.get("ok"):
            # 409 = another process polls this bot (e.g. an old job); 401 = token revoked
            time.sleep(30 if r.get("error_code") in (409, "network") else 120)
            continue
        for u in r.get("result", []):
            offset = u["update_id"] + 1
            if obg_avail:
                try:     # remember which groups the bot is in; handle the "Publish" button under the OBG draft
                    if u.get("message"):
                        obg_avail.remember_chat(u["message"].get("chat") or {})
                    mc = u.get("my_chat_member")
                    if mc:
                        obg_avail.remember_chat(mc.get("chat") or {},
                                                (mc.get("new_chat_member") or {}).get("status") not in ("left", "kicked"))
                    if u.get("callback_query"):
                        obg_avail.callback(api, tok, u["callback_query"], REPORT_TO, skip=(CHAT,))
                except Exception:
                    pass
            if u.get("message"):
                try:
                    handle(tok, u["message"])
                except Exception:
                    pass
        if obg_avail:
            try:
                obg_avail.tick(api, tok, REPORT_TO, skip=(CHAT,))
            except Exception:
                pass
        if obg_topics:
            try:
                obg_topics.tick(api, tok, REPORT_TO)
            except Exception:
                pass


if __name__ == "__main__":
    main()
