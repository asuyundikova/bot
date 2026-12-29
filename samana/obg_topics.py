"""OBG projects group with topics (bot AIDA GROUPS, t.me/onebrokergroup_projects).

One topic per OBG project, filled from the public site obgconnect.ae: cover picture, key facts (price from, unit mix,
handover, payment plan, status), link to the project page with brochures and availability. Plus an "Availability" topic
where the daily OBG availability goes after Aida's button (see obg_avail.py).
The watcher calls tick() on every loop; each call does one small step, so the bot stays responsive. Aida created the
group herself and asked for it to be filled; brokers are added by her. Standard library only."""
from __future__ import annotations

import html
import json
import re
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://www.obgconnect.ae"
GROUP = "@onebrokergroup_projects"
STATE = ROOT / "data" / "obg_topics.json"
FACTS = ["Price from", "Unit mix", "Handover", "Payment plan", "Status", "Developer", "Community"]
# Aida, 29.12.2026: only projects that have units on sale now; old (sold out) projects are not needed in the group.
KEEP = {"241-waterside", "arthouse-residences", "golf-grove", "il-vento", "jw-marriott-residences",
        "nasim-al-bahr-residences-the-luxury-coll", "native-haus", "the-lx", "uno-luxe-almarjanisland",
        "w-hotel-and-residences-al-marjan-island", "doubletree-by-hilton-west-5-residences"}
# The other projects do not get a topic of their own; like in the SAMANA group they go into shared topics.
COLLECTIONS = [
    ("ready", "✅ Ready Projects", ["cresswell-residences", "maya-v", "minati-homes-1", "nadine-residences-1-2",
                                    "prive-residence", "skyhills-2", "skyhills-3", "stella-maris", "trafford-residences",
                                    "vyb", "zazen-gardens", "zazen-ivy"]),
    ("sold", "🔒 Sold Out Projects", ["ola-residences", "palazzo-tissoli", "the-hub-residences"]),
    ("more", "🗂 More OBG Projects", ["aeternitas-tower", "at-85-residences", "divine-island-wyndham-residence-al-marja",
                                     "one-residence"]),
]
PAUSE = 4            # seconds between Telegram posts in the group
RETRY = 3600         # seconds before asking Telegram again when the bot has no rights yet


def _load() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(v: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE)


def _get(path: str) -> str:
    req = urllib.request.Request(SITE + path, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "ignore")


def slugs() -> list[str]:
    return sorted(set(re.findall(r'href="/projects/([a-z0-9-]+)"', _get("/site-map"))))


def _lines(page: str) -> list[str]:
    t = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    t = html.unescape(re.sub(r"<[^>]+>", "\n", t))
    return [x.strip() for x in t.split("\n") if x.strip()]


def parse(slug: str, page: str) -> dict:
    """Facts exactly as the page shows them; nothing is guessed."""
    ls = _lines(page)
    title = html.unescape((re.findall(r"<title>(.*?)</title>", page, re.S) or [""])[0])
    name = ""
    for i, x in enumerate(ls):                      # breadcrumb: Back / Projects / "/" / <name>
        if x == "Projects" and i + 2 < len(ls) and ls[i + 1] == "/":
            name = ls[i + 2]
            break
    name = name or title.split("|")[0].strip() or slug
    facts = {}
    for i, x in enumerate(ls[:-1]):
        if x in FACTS and x not in facts and ls[i + 1] not in FACTS and ls[i + 1] != "—" and len(ls[i + 1]) < 90:
            facts[x] = ls[i + 1]
    desc = html.unescape((re.findall(r'<meta name="description" content="(.*?)"', page, re.S) or [""])[0])
    about = ""
    for i, x in enumerate(ls[:-1]):
        if x.startswith("About ") and len(ls[i + 1]) > 120:
            about = ls[i + 1]
            break
    cover = re.search(r'(/api/public/cover/' + re.escape(slug) + r'[^"]*)"', page)
    return {"slug": slug, "name": name, "facts": facts, "about": about or desc,
            "cover": html.unescape(cover.group(1)) if cover else ""}


def card(p: dict) -> str:
    e = html.escape
    f = p["facts"]
    head = f"<b>{e(p['name'])}</b>"
    where = " · ".join(x for x in (f.get("Community"), f.get("Developer") and "by " + f["Developer"]) if x)
    lines = [head] + ([e(where)] if where else []) + [""]
    for k, label in (("Price from", "Price from"), ("Unit mix", "Units"), ("Handover", "Handover"),
                     ("Payment plan", "Payment plan"), ("Status", "Status")):
        if f.get(k):
            lines.append(f"• {label}: <b>{e(f[k])}</b>")
    about = p.get("about") or ""
    if about:
        if len(about) > 420:
            about = about[:420].rsplit(" ", 1)[0] + "…"
        lines += ["", e(about)]
    lines += ["", f'Brochure, payment plan, availability: <a href="{SITE}/projects/{p["slug"]}">{e(p["name"])} on OBG Connect</a>']
    out = "\n".join(lines)
    return out if len(out) <= 1000 else "\n".join(lines[:-3] + lines[-2:])     # photo caption limit is 1024


def _rights(api, tok: str) -> str:
    """'' when the bot can work in the group, else a plain reason for Aida."""
    chat = api(tok, "getChat", http_timeout=30, chat_id=GROUP)
    if not chat.get("ok"):
        return "я не вижу группу onebrokergroup_projects — добавь меня (AIDA Groups) в неё"
    if not chat["result"].get("is_forum"):
        return "в группе не включены «Темы» (настройки группы → Темы → включить)"
    me = api(tok, "getMe", http_timeout=30)
    m = api(tok, "getChatMember", http_timeout=30, chat_id=GROUP, user_id=(me.get("result") or {}).get("id"))
    r = m.get("result") or {}
    if r.get("status") != "administrator":
        return "я в группе не админ — сделай AIDA Groups администратором"
    if not r.get("can_manage_topics"):
        return "у меня нет права «Управление темами» — включи его в правах администратора AIDA Groups"
    return ""


def avail_target() -> tuple[int, int] | None:
    """(chat_id, topic id) of the Availability topic, for obg_avail."""
    st = _load()
    return (st["chat_id"], st["avail_thread"]) if st.get("chat_id") and st.get("avail_thread") else None


def tick(api, tok: str, report_to: int, now: float | None = None) -> str | None:
    now = now or time.time()
    st = _load()
    if st.get("chat_id") and st.get("pruned") != sorted(KEEP):        # drop topics of projects that are not kept
        st["queue"] = [x for x in st.get("queue") or [] if x in KEEP]
        gone = [x for x in st.get("topics") or {} if x not in KEEP]
        if gone:
            slug = gone[0]
            r = api(tok, "deleteForumTopic", http_timeout=30, chat_id=st["chat_id"], message_thread_id=st["topics"][slug])
            if r.get("ok") or "not found" in str(r.get("description", "")).lower() or "TOPIC_ID_INVALID" in str(r.get("description", "")):
                del st["topics"][slug]
                st.setdefault("removed", []).append(slug)
            else:
                st["wait_until"] = now + 600
            _save(st)
            time.sleep(1)
            return "prune"
        st["pruned"] = sorted(KEEP)
        _save(st)
        if st.get("removed"):
            api(tok, "sendMessage", http_timeout=30, chat_id=report_to,
                text=f"🧹 Группа OBG: убрала темы старых проектов — {len(st['removed'])}. Остались только проекты с наличием.")
    if st.get("chat_id") and st.get("scheme") != 2:                   # 29.12.2026: shared topics for old projects
        st["scheme"], st["done"] = 2, False
        _save(st)
    if st.get("done") or now < st.get("wait_until", 0):
        return None

    def tell(text: str) -> None:
        api(tok, "sendMessage", http_timeout=30, chat_id=report_to, text=text)
    if not st.get("chat_id"):
        why = _rights(api, tok)
        if why:
            st["wait_until"] = now + RETRY
            if st.get("told") != why:
                st["told"] = why
                tell(f"⚠️ Группа OBG с темами: пока не могу начать — {why}. Проверю снова через час.")
            _save(st)
            return "wait"
        st["chat_id"] = api(tok, "getChat", http_timeout=30, chat_id=GROUP)["result"]["id"]
        st["topics"], st["failed"] = {}, {}
        _save(st)
    if not st.get("queue") and not st.get("listed"):
        try:
            def order(slug):       # projects on sale first, then the rest by name
                try:
                    status = parse(slug, _get(f"/projects/{slug}"))["facts"].get("Status", "")
                except Exception:
                    status = ""
                return (status.lower() != "selling", slug)
            st["queue"] = sorted((x for x in slugs() if x in KEEP), key=order)
        except Exception as ex:
            st["wait_until"] = now + RETRY
            _save(st)
            tell(f"⚠️ Группа OBG: сайт OBG Connect не открылся ({str(ex)[:100]}). Попробую через час.")
            return "wait"
        st["listed"] = True
        _save(st)
        tell(f"🧱 Группа OBG: начинаю заводить темы — проектов на сайте OBG Connect: {len(st['queue'])}. Напишу, когда закончу.")
    if not st.get("avail_thread"):
        r = api(tok, "createForumTopic", http_timeout=30, chat_id=st["chat_id"], name="📋 Availability")
        if r.get("ok"):
            st["avail_thread"] = r["result"]["message_thread_id"]
            api(tok, "sendMessage", http_timeout=30, chat_id=st["chat_id"], message_thread_id=st["avail_thread"],
                parse_mode="HTML", disable_web_page_preview=True,
                text=f'Live availability of all OBG projects: <a href="{SITE}/availability">OBG Connect</a>. '
                     "Updates are posted here.")
        else:
            st["wait_until"] = now + RETRY
            tell(f"⚠️ Группа OBG: не получилось создать тему ({str(r.get('description'))[:120]}). Попробую через час.")
        _save(st)
        time.sleep(PAUSE)
        return "avail"
    if st.get("queue"):
        slug = st["queue"].pop(0)
        try:
            p = parse(slug, _get(f"/projects/{slug}"))
            r = api(tok, "createForumTopic", http_timeout=30, chat_id=st["chat_id"], name=p["name"][:120])
            if not r.get("ok"):
                raise RuntimeError(str(r.get("description"))[:120])
            thread = r["result"]["message_thread_id"]
            sent = {"ok": False}
            if p["cover"]:
                sent = api(tok, "sendPhoto", http_timeout=60, chat_id=st["chat_id"], message_thread_id=thread,
                           photo=SITE + p["cover"], caption=card(p), parse_mode="HTML")
            if not sent.get("ok"):
                sent = api(tok, "sendMessage", http_timeout=30, chat_id=st["chat_id"], message_thread_id=thread,
                           text=card(p), parse_mode="HTML", disable_web_page_preview=True)
            st["topics"][slug] = thread
            if not sent.get("ok"):
                st["failed"][slug] = "тема создана, карточка не отправилась"
        except Exception as ex:
            st["failed"][slug] = str(ex)[:120]
        _save(st)
        time.sleep(PAUSE)
        return "topic"
    posted = st.setdefault("posted", {})
    for key, title, members in COLLECTIONS:
        todo = [x for x in members if x not in posted]
        if not todo:
            continue
        threads = st.setdefault("collections", {})
        if key not in threads:
            r = api(tok, "createForumTopic", http_timeout=30, chat_id=st["chat_id"], name=title)
            if not r.get("ok"):
                st["wait_until"] = now + RETRY
                _save(st)
                return "wait"
            threads[key] = r["result"]["message_thread_id"]
            _save(st)
            time.sleep(PAUSE)
            return "collection"
        slug = todo[0]
        try:
            p = parse(slug, _get(f"/projects/{slug}"))
            sent = {"ok": False}
            if p["cover"]:
                sent = api(tok, "sendPhoto", http_timeout=60, chat_id=st["chat_id"], message_thread_id=threads[key],
                           photo=SITE + p["cover"], caption=card(p), parse_mode="HTML")
            if not sent.get("ok"):
                sent = api(tok, "sendMessage", http_timeout=30, chat_id=st["chat_id"], message_thread_id=threads[key],
                           text=card(p), parse_mode="HTML", disable_web_page_preview=True)
            posted[slug] = key if sent.get("ok") else "failed"
        except Exception as ex:
            posted[slug] = "failed"
            st.setdefault("failed", {})[slug] = str(ex)[:120]
        _save(st)
        time.sleep(PAUSE)
        return "card"
    st["done"] = True
    _save(st)
    bad = st.get("failed") or {}
    tell(f"✅ Группа OBG готова: тем по проектам с наличием — {len(st['topics'])}, плюс Availability, Ready Projects, "
         f"Sold Out Projects и More OBG Projects (в них карточек: {len(posted)})."
         + (f" Не получилось: {', '.join(bad)[:300]}." if bad else "")
         + " Посмотри группу и добавляй брокеров.")
    return "done"
