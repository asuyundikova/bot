"""База новостей: Telegram-каналы (t.me/s/...) и сайты (RSS / sitemap / страницы), метки через LLM, подбор под человека."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup

from . import db, llm, web
from .config import CFG
from .store import get_store

log = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (compatible; followup-news/1.0)"}


# ---------- сбор ----------

def parse_channel_html(html: str, channel: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    posts = []
    for msg in soup.select("div.tgme_widget_message[data-post]"):
        data_post = msg.get("data-post", "")
        try:
            post_id = int(data_post.rsplit("/", 1)[1])
        except (IndexError, ValueError):
            continue
        text_el = msg.select_one("div.tgme_widget_message_text")
        text = text_el.get_text("\n", strip=True) if text_el else ""
        t = msg.select_one("time[datetime]")
        date = t["datetime"][:10] if t else ""
        if not text:
            continue
        posts.append({"id": f"{channel}/{post_id}", "post_id": post_id, "channel": channel,
                      "date": date, "url": f"https://t.me/{channel}/{post_id}", "text": text})
    return posts


def fetch_channel(channel: str, since_id: int, max_pages: int = 5) -> list[dict]:
    """Только посты новее since_id. При первом запуске — последние ~2 страницы."""
    channel = channel.lstrip("@").strip()
    out: dict[int, dict] = {}
    before = None
    pages = max_pages if since_id else 2
    for _ in range(pages):
        url = f"https://t.me/s/{channel}" + (f"?before={before}" if before else "")
        r = requests.get(url, headers=UA, timeout=30)
        r.raise_for_status()
        posts = parse_channel_html(r.text, channel)
        if not posts:
            break
        for p in posts:
            if p["post_id"] > since_id:
                out[p["post_id"]] = p
        oldest = min(p["post_id"] for p in posts)
        if oldest <= since_id:
            break
        before = oldest
    return [out[k] for k in sorted(out)]


# ---------- метки ----------

TAG_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "relevant": {"type": "boolean",
                                 "description": "Полезно как повод написать покупателю/брокеру недвижимости Дубая"},
                    "summary": {"type": "string", "description": "1-2 предложения по-русски, только факты из поста"},
                    "kind": {"type": "string", "enum": ["launch", "price", "handover", "payment_plan", "market",
                                                        "regulation", "event", "other"]},
                    "areas": {"type": "array", "items": {"type": "string"}},
                    "developers": {"type": "array", "items": {"type": "string"}},
                    "types": {"type": "array", "items": {"type": "string"},
                              "description": "studio, 1BR, 2BR, 3BR, villa, townhouse, penthouse, commercial"},
                    "budget_min_aed": {"type": "integer", "description": "0, если неизвестно"},
                    "budget_max_aed": {"type": "integer", "description": "0, если неизвестно"},
                },
                "required": ["id", "relevant", "summary", "kind", "areas", "developers", "types",
                             "budget_min_aed", "budget_max_aed"],
            },
        }
    },
    "required": ["items"],
}


def _audience_hint() -> str:
    """Короткое описание запросов людей из списка — чтобы модель отбирала релевантное."""
    try:
        rows = get_store().all()
    except Exception:
        return ""
    bits = set()
    for r in rows:
        if r.get("status") in ("do_not_contact", "closed", "excluded"):
            continue
        for f in ("area", "property_type", "budget"):
            if r.get(f):
                bits.add(r[f].strip())
    return "; ".join(sorted(bits))[:1500]


def tag_posts(posts: list[dict], chunk: int = 8) -> list[dict]:
    hint = _audience_hint()
    out = []
    for i in range(0, len(posts), chunk):
        part = posts[i:i + chunk]
        body = "\n\n".join(f"### id={p['id']} дата={p['date']}\n{p['text'][:2500]}" for p in part)
        prompt = (
            "Размечаем посты для базы поводов follow-up брокера недвижимости в Дубае.\n"
            f"Запросы людей в базе (районы, типы, бюджеты): {hint or 'неизвестно'}\n"
            "relevant=false для рекламы курсов, мемов, вакансий, постов не про недвижимость ОАЭ и пустых анонсов.\n\n"
            + body
        )
        by_id = {p["id"]: p for p in part}
        for attempt in range(2):  # пропущенные моделью посты — ещё одна попытка, иначе они теряются
            try:
                res = llm.ask_json(prompt, TAG_SCHEMA)
            except Exception as e:
                log.warning("tag_posts: %s", e)
                res = {}
            for it in res.get("items", []):
                if it.get("id") in by_id:
                    out.append({**by_id.pop(it["id"]), **it})
            if not by_id:
                break
            body = "\n\n".join(f"### id={p['id']} дата={p['date']}\n{p['text'][:2500]}" for p in by_id.values())
            prompt = prompt.split("\n\n### id=")[0] + "\n\n" + body
        if by_id:
            log.warning("tag_posts: не размечены %s", ", ".join(by_id))
    return out


def load_sources() -> list[dict]:
    """sources.txt (tg / web) + каналы из FU_NEWS_CHANNELS. Строка: тип имя [адрес] [general]."""
    out, names = [], set()
    path = CFG.sources_path
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            kind, name = parts[0].lower(), parts[1].lstrip("@")
            if kind == "tg":
                out.append({"kind": "tg", "name": name, "general": "general" in parts[2:]})
            elif kind == "web" and len(parts) >= 3:
                out.append({"kind": "web", "name": name, "url": parts[2], "general": "general" in parts[3:]})
            names.add(name)
    for ch in CFG.news_channels:
        if ch.lstrip("@") not in names:
            out.append({"kind": "tg", "name": ch.lstrip("@"), "general": False})
    return out


def _seen(ids: list[str]) -> set[str]:
    if not ids:
        return set()
    with db.conn() as c:
        q = ",".join("?" * len(ids))
        rows = c.execute(f"SELECT id FROM seen WHERE id IN ({q})", ids).fetchall()
    return {r["id"] for r in rows}


def fetch_web_source(src: dict, first_run_limit: int = 15, max_age_days: int = 14,
                     with_articles: bool = True) -> list[dict]:
    """Новые статьи сайта (не виденные раньше), в формате постов для разметки."""
    items = web.fetch(src["url"])
    for it in items:
        it["id"] = web.item_id(src["name"], it["url"])
    already = _seen([it["id"] for it in items])
    fresh = [it for it in items if it["id"] not in already]
    if not already:
        fresh = fresh[:first_run_limit]  # первый запуск — только свежая верхушка
    fresh = fresh[:40]
    cutoff = (datetime.now() - timedelta(days=max_age_days)).strftime("%Y-%m-%d")
    out, skipped = [], []
    for it in fresh:
        if it["date"] and it["date"] < cutoff:
            skipped.append(it["id"])
            continue
        if with_articles and len(it.get("summary", "")) < 80 and "news.google.com" not in it["url"]:
            desc, d = web.article_summary(it["url"])
            it["summary"] = it.get("summary") or desc
            it["date"] = it["date"] or d
        if not web.keep(it, src.get("general", False)):
            skipped.append(it["id"])
            continue
        out.append({"id": it["id"], "channel": src["name"], "date": it["date"] or web.today(),
                    "url": it["url"], "text": f"{it['title']}\n{it.get('summary', '')}".strip()})
    _mark_seen(skipped)  # остальные помечаются после успешной разметки
    return out


def _mark_seen(ids: list[str]) -> None:
    if not ids:
        return
    with db.conn() as c:
        c.executemany("INSERT OR IGNORE INTO seen(id) VALUES(?)", [(i,) for i in ids])


def check_sources() -> list[dict]:
    """Проверка источников без LLM и без записи состояния: сколько видно и что сверху."""
    res = []
    for src in load_sources():
        try:
            if src["kind"] == "tg":
                posts = fetch_channel(src["name"], 0, max_pages=1)
                top = posts[-1] if posts else None
                res.append({"source": src["name"], "kind": "tg", "ok": bool(posts), "items": len(posts),
                            "newest": (top["date"] + " " + top["text"][:80]) if top else ""})
            else:
                items = web.fetch(src["url"])
                res.append({"source": src["name"], "kind": "web", "ok": bool(items), "items": len(items),
                            "newest": ((items[0]["date"] or "") + " " + items[0]["title"][:80]) if items else ""})
        except Exception as e:
            res.append({"source": src["name"], "kind": src["kind"], "ok": False, "items": 0, "newest": str(e)[:120]})
    return res


def _give_up(item_id: str, limit: int = 3) -> bool:
    """Пост, который модель не разметила `limit` раз подряд, больше не держит очередь канала."""
    key = f"tag_fail:{item_id}"
    n = (db.kv_get(key, 0) or 0) + 1
    db.kv_set(key, n)
    return n >= limit


def _save_channel_state(tg_max: dict[str, int], untagged: list[dict]) -> None:
    """Канал считается прочитанным до последнего поста, кроме неразмеченных: с них начнём в следующий раз."""
    first_untagged: dict[str, int] = {}
    for p in untagged:
        if "post_id" in p:
            first_untagged[p["channel"]] = min(p["post_id"], first_untagged.get(p["channel"], p["post_id"]))
    with db.conn() as c:
        prev = {r["channel"]: r["last_post_id"] for r in c.execute("SELECT * FROM channel_state")}
        for ch, mx in tg_max.items():
            pos = min(mx, first_untagged[ch] - 1) if ch in first_untagged else mx
            pos = max(pos, prev.get(ch, 0))
            c.execute("INSERT INTO channel_state VALUES(?,?) ON CONFLICT(channel) DO UPDATE SET "
                      "last_post_id=excluded.last_post_id", (ch, pos))


def collect() -> dict:
    """Ежедневный сбор: новое с прошлого запуска -> метки -> база + markdown-файл дня."""
    CFG.ensure_dirs()
    stats = {"fetched": 0, "relevant": 0, "untagged": 0, "errors": [], "by_source": {}}
    fresh: list[dict] = []
    tg_max: dict[str, int] = {}
    with db.conn() as c:
        state = {r["channel"]: r["last_post_id"] for r in c.execute("SELECT * FROM channel_state")}
    today = datetime.now().strftime("%Y-%m-%d")
    for src in load_sources():
        name = src["name"]
        off_until = db.kv_get(f"src_off:{name}", "")
        if off_until and off_until > today:
            continue  # временно отключён после повторных ошибок
        try:
            if src["kind"] == "tg":
                posts = fetch_channel(name, state.get(name, 0))
                if posts:  # позицию канала двигаем только после разметки (см. ниже)
                    tg_max[name] = max(p["post_id"] for p in posts)
                if src.get("general"):
                    posts = [p for p in posts if web.REAL_ESTATE_RE.search(p["text"])]
            else:
                posts = fetch_web_source(src)
        except Exception as e:
            fails = (db.kv_get(f"src_fail:{name}", 0) or 0) + 1
            db.kv_set(f"src_fail:{name}", fails)
            if fails >= 3:
                until = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
                db.kv_set(f"src_off:{name}", until)
                db.kv_set(f"src_fail:{name}", 0)
                stats["errors"].append(f"{name}: отключён до {until} после 3 ошибок подряд ({str(e)[:100]})")
            elif fails == 1:
                stats["errors"].append(f"{name}: {str(e)[:150]}")  # о повторах не напоминаем
            continue
        db.kv_set(f"src_fail:{name}", 0)
        stats["by_source"][name] = len(posts)
        fresh.extend(posts)
    stats["fetched"] = len(fresh)
    if not fresh:
        _save_channel_state(tg_max, [])
        return stats
    day = datetime.now().strftime("%Y-%m-%d")
    with (CFG.news_dir / "raw" / f"{day}.jsonl").open("a", encoding="utf-8") as f:
        f.write("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in fresh))
    tagged = tag_posts(fresh)
    done = {t["id"] for t in tagged}
    untagged = [p for p in fresh if p["id"] not in done and not _give_up(p["id"])]
    stats["untagged"] = len(untagged)
    _save_channel_state(tg_max, untagged)
    _mark_seen([t["id"] for t in tagged if ":" in t["id"]])  # неразмеченные — снова в следующий раз
    relevant = [t for t in tagged if t.get("relevant")]
    with db.conn() as c:
        for t in tagged:
            tags = {k: t.get(k) for k in ("kind", "areas", "developers", "types", "budget_min_aed", "budget_max_aed")}
            c.execute("INSERT OR REPLACE INTO news(id,channel,date,url,text,summary,tags,relevant) "
                      "VALUES(?,?,?,?,?,?,?,?)",
                      (t["id"], t["channel"], t["date"], t["url"], t["text"] if t.get("relevant") else "",
                       t.get("summary", ""), json.dumps(tags, ensure_ascii=False), int(bool(t.get("relevant")))))
        cutoff = (datetime.now() - timedelta(days=CFG.news_keep_days)).strftime("%Y-%m-%d")
        c.execute("DELETE FROM news WHERE date < ?", (cutoff,))
    if relevant:
        md = [f"# Новости {day}\n"]
        for t in relevant:
            md.append(f"## {t.get('summary', '')}\n- источник: {t['url']} ({t['date']})\n- тип: {t.get('kind')}\n"
                      f"- районы: {', '.join(t.get('areas') or [])}\n- застройщики: {', '.join(t.get('developers') or [])}\n"
                      f"- форматы: {', '.join(t.get('types') or [])}\n"
                      f"- бюджет AED: {t.get('budget_min_aed') or '?'}–{t.get('budget_max_aed') or '?'}\n")
        with (CFG.news_dir / f"{day}.md").open("a", encoding="utf-8") as f:
            f.write("\n".join(md) + "\n")
    stats["relevant"] = len(relevant)
    return stats


# ---------- подбор новости под человека ----------

def _norm(s: str) -> str:
    return re.sub(r"[^a-zа-я0-9]+", " ", (s or "").lower()).strip()


def _budget_aed(s: str) -> float:
    """'до 1.5M AED' -> 1_500_000; '800k' -> 800_000; 0 если не распознали."""
    s = (s or "").lower().replace(",", ".")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(m|млн|mln|k|к|тыс)?", s)
    if not m:
        return 0
    v = float(m.group(1))
    unit = m.group(2) or ""
    if unit in ("m", "млн", "mln"):
        v *= 1_000_000
    elif unit in ("k", "к", "тыс"):
        v *= 1_000
    if "$" in s or "usd" in s:
        v *= 3.67
    return v if v > 10_000 else 0


def score_news(row: dict, tags: dict) -> int:
    score = 0
    areas = _norm(row.get("area"))
    for a in tags.get("areas") or []:
        if _norm(a) and _norm(a) in areas:
            score += 5
    ptype = _norm(row.get("property_type"))
    for t in tags.get("types") or []:
        if _norm(t) and _norm(t) in ptype:
            score += 3
    hay = _norm(" ".join([row.get("interest", ""), row.get("sent", ""), row.get("last_topic", "")]))
    for d in tags.get("developers") or []:
        if _norm(d) and _norm(d) in hay:
            score += 4
    b = _budget_aed(row.get("budget", ""))
    lo, hi = tags.get("budget_min_aed") or 0, tags.get("budget_max_aed") or 0
    if score and b and (lo or hi):  # бюджет — только усилитель, сам по себе не повод
        if (not lo or lo <= b * 1.15) and (not hi or hi >= b * 0.7):
            score += 2
    if tags.get("kind") == "market":
        score += 1  # общий рынок — запасной повод для всех
    return score


def candidates_for(row: dict, limit: int = 4, days: int = 21, exclude: set[str] | None = None) -> list[dict]:
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    with db.conn() as c:
        items = [dict(r) for r in c.execute(
            "SELECT * FROM news WHERE relevant=1 AND date>=? ORDER BY date DESC", (since,))]
    scored = []
    for it in items:
        if exclude and it["id"] in exclude:
            continue
        tags = json.loads(it["tags"] or "{}")
        s = score_news(row, tags)
        if s > 0:
            scored.append((s, it["date"], it))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [it for _, _, it in scored[:limit]]
