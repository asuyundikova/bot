"""Группа OBG: темы с материалами — в стиле Аиды, пустые старые темы — удалить (её команда 29.12.2026).

Стиль: «НАЗВАНИЕ - локация», значок домика у жилых проектов и портфеля у офисных. Аида раньше сама завела
в группе пустые темы в таком виде; бот находит их, берёт у них точное название и значок домика, переносит на
свои темы (где карточка, брошюра, фото, видео, планировки) и удаляет пустые дубли. Темы без домика (например
её «Latest Availabilities») не трогает — только называет их в отчёте. Повторный запуск безопасен.
"""
from __future__ import annotations

import json
import time
from collections import Counter

import requests

from .config import CFG
from .obg_brochures import TOPICS, _token

LAST = CFG.data_dir / "obg_restyle_last.json"
# slug -> (слова, по которым узнаём её тему; запасное название; офисный ли проект)
STYLE = {
    "241-waterside": (["241"], "241 WATERSIDE - Dubai Islands", False),
    "arthouse-residences": (["ARTHOUSE"], "ARTHOUSE RESIDENCES - Al Marjan, RAK", False),
    "doubletree-by-hilton-west-5-residences": (["DOUBLETREE"], "DOUBLETREE by HILTON - Jumeirah Garden City", False),
    "golf-grove": (["GOLF", "GROVE"], "GOLF GROVE - IMPZ (Production City)", False),
    "il-vento": (["VENTO"], "IL VENTO - Dubai Maritime City", False),
    "jw-marriott-residences": (["MARRIOTT"], "JW MARRIOTT RESIDENCES - Al Marjan, RAK", False),
    "nasim-al-bahr-residences-the-luxury-coll": (["NASIM"], "NASIM AL BAHR RESIDENCES - Al Marjan, RAK", False),
    "native-haus": (["NATIVE"], "NATIVE HAUS - JVT", False),
    "the-lx": (["LX"], "THE LX - Arjan, Offices & Retail", True),
    "uno-luxe-almarjanisland": (["UNO"], "UNO LUXE - Al Marjan, RAK", False),
    "w-hotel-and-residences-al-marjan-island": (["W"], "W RESIDENCES - Al Marjan, RAK", False),
}


def _words(name: str) -> list[str]:
    return "".join(c if c.isalnum() else " " for c in name.upper()).split()


def match(name: str) -> str | None:
    """Какому нашему проекту соответствует её тема (по названию до тире)."""
    w = _words(name.split(" - ")[0])
    hits = [s for s, (keys, _, _) in STYLE.items() if all(k in w for k in keys)]
    hits = [s for s in hits if STYLE[s][0] != ["W"] or w[:1] == ["W"]]         # «W RESIDENCES», а не любая буква W
    return hits[0] if len(hits) == 1 else None


def run(api=None, pause: float = 0.12, top: int | None = None, only_delete: list[str] | None = None) -> dict:
    """only_delete — названия её тем, которые надо только удалить (без переименования остальных)."""
    st = json.loads(TOPICS.read_text(encoding="utf-8")) if TOPICS.exists() else {}
    chat, mine = st.get("chat_id"), st.get("topics") or {}
    out = {"renamed": 0, "deleted": [], "kept": [], "failed": {}}
    if not chat or not mine:
        out["failed"]["*"] = "группа OBG с темами ещё не создана ботом"
        return out
    tok = _token()

    def tg_api(method: str, data: dict) -> dict:
        return requests.post(f"https://api.telegram.org/bot{tok}/{method}", data=data, timeout=60).json()
    raw = api or tg_api

    def call(method: str, **data) -> dict:
        for _ in range(6):
            r = raw(method, {"chat_id": chat, **data})
            wait = (r.get("parameters") or {}).get("retry_after")
            if not wait:
                return r
            time.sleep(min(int(wait), 120) + 1)
        return r
    ours = set(mine.values()) | set((st.get("collections") or {}).values()) | {st.get("avail_thread")}
    if top is None:                      # номер последнего сообщения группы: тихое сообщение в General, сразу удаляем
        r = call("sendMessage", text="·", disable_notification=True)
        if not r.get("ok"):
            out["failed"]["*"] = str(r.get("description"))[:150]
            return out
        top = r["result"]["message_id"]
        call("deleteMessage", message_id=top)
    old = {}                             # её темы: номер -> {name, icon}
    for i in range(2, top):
        if i in ours:
            continue
        r = call("reopenForumTopic", message_thread_id=i)
        why = str(r.get("description") or "")
        if "not enough rights" in why:
            out["failed"]["*"] = "у бота нет права управлять темами (Manage topics) в группе OBG"
            return out
        if r.get("ok") or "NOT_MODIFIED" in why.upper():
            m = call("sendMessage", message_thread_id=i, text="·", disable_notification=True)
            res = m.get("result") or {}
            made = (res.get("reply_to_message") or {}).get("forum_topic_created")
            if m.get("ok"):
                call("deleteMessage", message_id=res["message_id"])
            if m.get("ok") and made and res.get("message_thread_id") == i:
                old[i] = {"name": made.get("name") or "", "icon": made.get("icon_custom_emoji_id") or ""}
        if pause:
            time.sleep(pause)
    if only_delete is not None:
        want = {x.strip().lower() for x in only_delete}
        for i, v in sorted(old.items()):
            if v["name"].strip().lower() not in want:
                out["kept"].append(v["name"])
                continue
            r = call("deleteForumTopic", message_thread_id=i)
            if r.get("ok"):
                out["deleted"].append(v["name"])
            else:
                out["failed"][v["name"][:40]] = str(r.get("description"))[:120]
        if not out["deleted"] and not out["failed"]:
            out["failed"]["*"] = "такой темы не нашла"
        (LAST.parent / "obg_restyle_drop.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return out
    icons = Counter(v["icon"] for v in old.values() if v["icon"])
    house = icons.most_common(1)[0][0] if icons else ""
    case = ""
    for s in (raw("getForumTopicIconStickers", {}).get("result") or []):
        if s.get("emoji") == "💼":
            case = s.get("custom_emoji_id") or ""
        if not house and s.get("emoji") in ("🏠", "🏡"):
            house = s.get("custom_emoji_id") or ""
    hers = {}
    for v in old.values():
        s = match(v["name"])
        if s and v["icon"] == house:
            hers[s] = v["name"]
    for slug, thread in mine.items():
        if slug not in STYLE:
            continue
        _, fallback, office = STYLE[slug]
        data = {"message_thread_id": thread, "name": (hers.get(slug) or fallback)[:128]}
        icon = (case or house) if office else house
        if icon:
            data["icon_custom_emoji_id"] = icon
        r = call("editForumTopic", **data)
        if r.get("ok") or "NOT_MODIFIED" in str(r.get("description")).upper():
            out["renamed"] += 1
        else:
            out["failed"][slug] = str(r.get("description"))[:120]
        time.sleep(pause)
    for i, v in sorted(old.items()):
        if not (house and v["icon"] == house):          # не «домик» — не наша забота, оставляем
            out["kept"].append(v["name"])
            continue
        r = call("deleteForumTopic", message_thread_id=i)
        if r.get("ok"):
            out["deleted"].append(v["name"])
        else:
            out["failed"][v["name"][:40]] = str(r.get("description"))[:120]
        time.sleep(pause)
    LAST.parent.mkdir(parents=True, exist_ok=True)
    LAST.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M"), "top": top, "found": len(old), **out},
                               ensure_ascii=False), encoding="utf-8")
    return out
