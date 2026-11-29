"""Новости с сайтов: RSS/Atom, sitemap или обычная страница раздела (формат определяется сам)."""
from __future__ import annotations

import hashlib
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept-Language": "en,ru;q=0.8"}

# для общих лент (WAM, общие новости): пропускаем к LLM только то, что похоже на недвижимость
REAL_ESTATE_RE = re.compile(
    r"real estate|property|properties|realty|off-plan|off plan|developer|villa|apartment|tower|"
    r"housing|mortgage|rent|tenan|landlord|freehold|golden visa|dld|land department|rera|"
    r"emaar|damac|sobha|nakheel|meraas|aldar|binghatti|ellington|danube|azizi|omniyat|select group|"
    r"недвижим|застройщ|квартир|вилл|аренд|ипотек|девелопер|"
    r"عقار|عقارات|إسكان|الأراضي",
    re.I,
)


def _ln(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _text(el, *names) -> str:
    for child in el:
        if _ln(child.tag) in names:
            if _ln(child.tag) == "link" and child.get("href"):
                return child.get("href").strip()
            return "".join(child.itertext()).strip()
    return ""


def _date(s: str) -> str:
    s = (s or "").strip()
    if not s:
        return ""
    try:
        return parsedate_to_datetime(s).strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        pass
    m = re.search(r"\d{4}-\d{2}-\d{2}", s)
    return m.group(0) if m else ""


def _clean_html(s: str) -> str:
    return re.sub(r"\s+", " ", BeautifulSoup(s or "", "html.parser").get_text(" ")).strip()


def item_id(source: str, url: str) -> str:
    return f"{source}:{hashlib.sha1(url.encode()).hexdigest()[:12]}"


def parse_xml(content: bytes | str) -> list[dict]:
    """RSS 2.0 / Atom / sitemap (в том числе Google News sitemap)."""
    root = ET.fromstring(content if isinstance(content, bytes) else content.encode())
    kind = _ln(root.tag)
    out = []
    if kind in ("rss", "rdf"):
        for it in root.iter():
            if _ln(it.tag) != "item":
                continue
            out.append({"url": _text(it, "link", "guid"), "title": _clean_html(_text(it, "title")),
                        "summary": _clean_html(_text(it, "description", "encoded"))[:1500],
                        "date": _date(_text(it, "pubdate", "date"))})
    elif kind == "feed":
        for it in root:
            if _ln(it.tag) != "entry":
                continue
            link = ""
            for ch in it:
                if _ln(ch.tag) == "link" and ch.get("rel", "alternate") == "alternate":
                    link = ch.get("href", "")
            out.append({"url": link, "title": _clean_html(_text(it, "title")),
                        "summary": _clean_html(_text(it, "summary", "content"))[:1500],
                        "date": _date(_text(it, "published", "updated"))})
    elif kind == "urlset":
        for u in root:
            if _ln(u.tag) != "url":
                continue
            title = date = ""
            for ch in u.iter():
                n = _ln(ch.tag)
                if n == "title":
                    title = (ch.text or "").strip()
                elif n in ("publication_date", "lastmod") and not date:
                    date = _date(ch.text or "")
            loc = _text(u, "loc")
            if not title:  # обычный sitemap без заголовков — берём слаг
                title = urlparse(loc).path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
            out.append({"url": loc, "title": title, "summary": "", "date": date})
    elif kind == "sitemapindex":
        raise ValueError("это индекс sitemap — укажи конкретный sitemap раздела")
    return [o for o in out if o["url"] and o["title"]]


_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+){3,}", re.I)


def parse_section_html(html: str, base_url: str) -> tuple[list[dict], str]:
    """Страница раздела: ссылки на статьи + адрес RSS из <link rel=alternate>, если есть."""
    soup = BeautifulSoup(html, "html.parser")
    feed = ""
    for l in soup.find_all("link", rel="alternate"):
        if "rss" in (l.get("type") or "") or "atom" in (l.get("type") or ""):
            feed = urljoin(base_url, l.get("href", ""))
            break
    host = urlparse(base_url).netloc.replace("www.", "")
    seen, out = set(), []
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"]).split("#")[0]
        p = urlparse(url)
        if p.netloc.replace("www.", "") != host or url in seen:
            continue
        title = re.sub(r"\s+", " ", a.get_text(" ")).strip()
        if len(title) < 30:
            h = a.find_parent(["h1", "h2", "h3", "h4"]) or a.find(["h1", "h2", "h3", "h4"])
            title = re.sub(r"\s+", " ", h.get_text(" ")).strip() if h else title
        # похоже на статью: длинный слаг или id в пути, и осмысленный заголовок
        if len(title) < 30 or len(title) > 250:
            continue
        if not (_SLUG.search(p.path) or re.search(r"/\d{4,}", p.path)):
            continue
        seen.add(url)
        out.append({"url": url, "title": title, "summary": "", "date": ""})
    return out, feed


def article_summary(url: str) -> tuple[str, str]:
    """(описание, дата) из og:description / meta description / первого абзаца статьи."""
    try:
        r = requests.get(url, headers=UA, timeout=25)
        r.raise_for_status()
    except Exception:
        return "", ""
    soup = BeautifulSoup(r.text, "html.parser")
    desc = ""
    for sel in ({"property": "og:description"}, {"name": "description"}, {"name": "twitter:description"}):
        m = soup.find("meta", attrs=sel)
        if m and m.get("content"):
            desc = m["content"].strip()
            break
    paras = [p.get_text(" ", strip=True) for p in soup.select("article p, main p")[:6]]
    body = " ".join(p for p in paras if len(p) > 60)
    date = ""
    m = soup.find("meta", attrs={"property": "article:published_time"})
    if m and m.get("content"):
        date = _date(m["content"])
    return (desc + ("\n" + body if body else ""))[:2000], date


def fetch(url: str) -> list[dict]:
    """Любой из форматов -> список {url,title,summary,date}, от новых к старым как на источнике."""
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "").lower()
    head = r.content[:300].lstrip().lower()
    if "xml" in ctype or head.startswith(b"<?xml") or head.startswith(b"<rss") or head.startswith(b"<feed") \
            or head.startswith(b"<urlset"):
        return parse_xml(r.content)
    items, feed = parse_section_html(r.text, url)
    if feed and feed != url:
        try:
            via_feed = fetch(feed)
            if via_feed:
                return via_feed
        except Exception as e:
            log.info("RSS %s не открылся (%s), беру ссылки со страницы", feed, e)
    return items


def keep(item: dict, general: bool) -> bool:
    if not general:
        return True
    return bool(REAL_ESTATE_RE.search(item.get("title", "") + " " + item.get("summary", "")))


def today() -> str:
    return datetime.now().strftime("%Y-%m-%d")
