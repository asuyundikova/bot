"""OBG availability -> Telegram groups of agencies (bot AIDA GROUPS).

Source: the public broker page obgcrm.my.site.com/broker/availability (no login; the page itself loads this JSON).
Once a day (10:00 Dubai, not on Sunday) the watcher compares the list with the one published last time and, if
something changed, sends Aida a draft with a button. Nothing goes to a group until she presses "Publish".
Groups = Telegram groups the bot is a member of whose title has "OBG" or "One Broker". Standard library only."""
from __future__ import annotations

import html
import json
import re
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = "https://obgcrm.my.site.com/broker/availability"
URL = ("https://obgcrm.my.site.com/broker/webruntime/api/apex/execute?cacheable=true&classname=%40udd%2F01pNM008MbkbBV6"
       "&isContinuation=false&method=getAvailability&namespace=&language=en-US&asGuest=true&htmlEncode=false")
STATE = ROOT / "data" / "obg_avail.json"
GROUPS = ROOT / "data" / "tg_groups.json"
TITLE_RX = re.compile(r"\bOBG\b|one\s*broker", re.I)
DUBAI = timezone(timedelta(hours=4))
HOUR = 10


def _load(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save(p: Path, v) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


# ---------- groups the bot is in ----------

def remember_chat(chat: dict, member: bool = True) -> None:
    if (chat or {}).get("type") not in ("group", "supergroup"):
        return
    g = _load(GROUPS, {})
    cid = str(chat["id"])
    if member:
        if (g.get(cid) or {}).get("title") == chat.get("title"):
            return
        g[cid] = {"title": chat.get("title") or ""}
    elif cid in g:
        del g[cid]
    else:
        return
    _save(GROUPS, g)


def _projects_group() -> tuple[int, int] | None:
    """The OBG projects group with topics: availability goes into its "Availability" topic."""
    st = _load(ROOT / "data" / "obg_topics.json", {})
    return (st["chat_id"], st["avail_thread"]) if st.get("chat_id") and st.get("avail_thread") else None


def obg_groups(skip: tuple = ()) -> list[tuple[int, str]]:
    g = _load(GROUPS, {})
    out = {int(k): v.get("title", "") for k, v in g.items()
           if int(k) not in skip and TITLE_RX.search(v.get("title", ""))}
    pg = _projects_group()
    if pg:
        out[pg[0]] = g.get(str(pg[0]), {}).get("title") or "OBG Projects"
    return sorted(out.items(), key=lambda x: x[1].lower())


# ---------- availability ----------

def fetch() -> dict:
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        d = json.load(r)["returnValue"]
    units = {}
    for p in d.get("projects") or []:
        for u in p.get("units") or []:
            units[u["name"]] = {"project": p.get("name", ""), "beds": u.get("beds", ""), "price": u.get("price") or 0,
                                "size": u.get("size") or 0}
    projects = [{"name": p.get("name", ""), "location": p.get("location", ""), "emirate": p.get("emirate", ""),
                 "count": p.get("availableCount") or len(p.get("units") or [])} for p in d.get("projects") or []]
    return {"date": d.get("asOfDateLabel", ""), "projects": projects, "units": units}


def _m(x: float) -> str:
    return f"{x / 1e6:.2f}".rstrip("0").rstrip(".") + "M"


def _b(x: str) -> str:
    return "Studio" if x == "STUDIO" else x.replace(" ", "")


def _beds(units: list[dict]) -> str:
    order = ["STUDIO", "1 BR", "2 BR", "3 BR", "4 BR", "5 BR", "6 BR"]
    have = sorted({u["beds"].upper() for u in units if u.get("beds")}, key=lambda b: order.index(b) if b in order else 99)
    if not have:
        return ""
    return _b(have[0]) if len(have) == 1 else f"{_b(have[0])} – {_b(have[-1])}"


def diff(old: dict | None, new: dict) -> dict:
    if not old:
        return {"added": [], "gone": [], "price": [], "first": True}
    o, n = old.get("units") or {}, new["units"]
    return {"added": sorted(k for k in n if k not in o), "gone": sorted(k for k in o if k not in n),
            "price": sorted(k for k in n if k in o and o[k].get("price") and n[k]["price"] != o[k]["price"]), "first": False}


def changed(d: dict) -> bool:
    return d["first"] or bool(d["added"] or d["gone"] or d["price"])


def text(new: dict, d: dict, old: dict | None = None) -> str:
    e = html.escape
    by: dict[str, list] = {}
    for u in new["units"].values():
        by.setdefault(u["project"], []).append(u)
    lines = [f"<b>OBG | Project Availability — {e(new['date'].title())}</b>",
             f"{len(new['projects'])} projects · {len(new['units'])} units available", ""]
    for em in sorted({p["emirate"] for p in new["projects"]}):
        lines.append(f"<b>{e(em.upper())}</b>")
        for p in sorted((p for p in new["projects"] if p["emirate"] == em), key=lambda p: p["name"].lower()):
            us = by.get(p["name"], [])
            prices = [u["price"] for u in us if u["price"]]
            tail = f" · from AED {_m(min(prices))}" if prices else ""
            beds = _beds(us)
            lines.append(f"• <b>{e(p['name'])}</b> ({e(p['location'])}) — {p['count']} units"
                         f"{' · ' + beds if beds else ''}{tail}")
        lines.append("")
    if not d["first"]:
        def names(keys, fmt):
            shown = [fmt(k) for k in keys[:12]]
            return ", ".join(shown) + (f" and {len(keys) - 12} more" if len(keys) > 12 else "")
        if d["added"]:
            lines.append("🆕 <b>New:</b> " + names(d["added"], lambda k: f"{e(k)} ({e(new['units'][k]['beds'])}, AED {_m(new['units'][k]['price'])})"))
        if d["gone"]:
            lines.append("✅ <b>Sold / off the list:</b> " + names(d["gone"], e))
        if d["price"]:
            ou = (old or {}).get("units") or {}
            lines.append("💰 <b>Price changed:</b> " + names(
                d["price"], lambda k: f"{e(k)} AED {_m(ou.get(k, {}).get('price') or 0)} → {_m(new['units'][k]['price'])}"))
        lines.append("")
    lines.append(f'Full list with unit sizes and prices: <a href="{PAGE}">OBG availability</a>')
    out = "\n".join(lines)
    return out if len(out) <= 3900 else out[:3850].rsplit("\n", 1)[0] + f'\n…\n<a href="{PAGE}">OBG availability</a>'


# ---------- daily draft and publishing ----------

def tick(api, tok: str, report_to: int, skip: tuple = (), now: datetime | None = None) -> str | None:
    """Called from the watcher loop. Returns what it did (for tests)."""
    now = now or datetime.now(DUBAI)
    st = _load(STATE, {})
    today = now.date().isoformat()
    if now.weekday() == 6 or now.hour < HOUR or now.hour >= HOUR + 3 or st.get("checked") == today:
        return None
    st["checked"] = today
    _save(STATE, st)
    try:
        new = fetch()
    except Exception as ex:
        api(tok, "sendMessage", http_timeout=30, chat_id=report_to,
            text=f"⚠️ OBG availability: страница наличия не открылась ({str(ex)[:120]}). Сегодня черновика не будет.")
        return "error"
    d = diff(st.get("published"), new)
    if not changed(d):
        return "same"
    groups = obg_groups(skip)
    st["pending"] = new
    _save(STATE, st)
    body = text(new, d, st.get("published"))
    if groups:
        head = f"📋 Черновик наличия OBG. Групп с OBG в названии, где я состою: {len(groups)}."
        kb = {"inline_keyboard": [[{"text": f"✅ Опубликовать в {len(groups)} групп", "callback_data": "obg:post"},
                                   {"text": "Пропустить", "callback_data": "obg:skip"}]]}
    else:
        head = ("📋 Черновик наличия OBG. Публиковать пока некуда: меня нет ни в одной группе с «OBG» или "
                "«One Broker» в названии. Добавь меня в эти группы — и кнопка появится в следующем черновике.")
        kb = None
    api(tok, "sendMessage", http_timeout=30, chat_id=report_to, text=head)
    p = {"chat_id": report_to, "text": body, "parse_mode": "HTML", "disable_web_page_preview": True}
    if kb:
        p["reply_markup"] = kb
    api(tok, "sendMessage", http_timeout=30, **p)
    return "draft"


def callback(api, tok: str, cq: dict, report_to: int, skip: tuple = ()) -> str | None:
    """Button under the draft. Only Aida's presses count."""
    data = cq.get("data") or ""
    if not data.startswith("obg:") or (cq.get("from") or {}).get("id") != report_to:
        return None
    api(tok, "answerCallbackQuery", http_timeout=30, callback_query_id=cq["id"])
    msg = cq.get("message") or {}
    st = _load(STATE, {})
    pending = st.get("pending")

    def close(note: str) -> None:
        api(tok, "editMessageReplyMarkup", http_timeout=30, chat_id=report_to, message_id=msg.get("message_id"),
            reply_markup={"inline_keyboard": []})
        api(tok, "sendMessage", http_timeout=30, chat_id=report_to, text=note)
    if data == "obg:skip" or not pending:
        st.pop("pending", None)
        _save(STATE, st)
        close("Пропустила: в группы ничего не ушло." if pending else "Этот черновик уже обработан.")
        return "skip"
    body = text(pending, diff(st.get("published"), pending), st.get("published"))
    ok, bad = 0, []
    pg = _projects_group()
    for cid, title in obg_groups(skip):
        extra = {"message_thread_id": pg[1]} if pg and cid == pg[0] else {}
        r = api(tok, "sendMessage", http_timeout=30, chat_id=cid, text=body, parse_mode="HTML",
                disable_web_page_preview=True, **extra)
        if r.get("ok"):
            ok += 1
        else:
            bad.append(title)
        time.sleep(1.5)
    st["published"], st["published_at"] = pending, datetime.now(DUBAI).isoformat(timespec="minutes")
    st.pop("pending", None)
    _save(STATE, st)
    close(f"✅ Наличие OBG опубликовано в группах: {ok}." + (f" Не получилось: {', '.join(bad)[:300]}." if bad else ""))
    return "posted"
