import json

from fu import news, web

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>GN</title>
<item><title>Emaar launches new tower in Dubai Creek Harbour</title><link>https://gulfnews.com/a/emaar-launches-new-tower-1.1</link>
<description>&lt;p&gt;1-3BR from AED 1.6M, 70/30 plan&lt;/p&gt;</description><pubDate>Fri, 27 Nov 2026 10:00:00 +0400</pubDate></item>
<item><title>Football results</title><link>https://gulfnews.com/sport/x-1.2</link><pubDate>Fri, 27 Nov 2026 09:00:00 +0400</pubDate></item>
</channel></rss>"""
ATOM = b"""<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>DLD: November transactions</title><link rel="alternate" href="https://x.ae/dld-november-transactions"/>
<updated>2026-11-28T08:00:00Z</updated><summary>AED 50B</summary></entry></feed>"""
SITEMAP = b"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"
 xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">
<url><loc>https://english.alarabiya.net/business/property/2026/11/28/sobha-hartland</loc>
<news:news><news:publication_date>2026-11-28T09:00:00Z</news:publication_date><news:title>Sobha opens sales in Hartland 2</news:title></news:news></url>
<url><loc>https://english.alarabiya.net/business/property/2026/11/27/plain-slug-without-title</loc><lastmod>2026-11-27</lastmod></url>
</urlset>"""
HTML = """<html><head><title>Property</title></head><body>
<a href="/business/property">Property</a>
<a href="/business/property/dubai-rents-rise-in-jvc-and-dubai-south-1.500300">Dubai rents rise in JVC and Dubai South as demand grows</a>
<h3><a href="https://www.khaleejtimes.com/business/realty/binghatti-new-launch-in-business-bay">Binghatti</a> Binghatti unveils new launch</h3>
<a href="https://other.com/some-long-article-slug-here">External article that should be ignored by parser</a>
<a href="/about-us">About us and our long history of journalism</a>
</body></html>"""


def test_rss_atom_sitemap():
    r = web.parse_xml(RSS)
    assert r[0]["title"].startswith("Emaar") and r[0]["date"] == "2026-11-27"
    assert r[0]["summary"] == "1-3BR from AED 1.6M, 70/30 plan"
    a = web.parse_xml(ATOM)
    assert a == [{"url": "https://x.ae/dld-november-transactions", "title": "DLD: November transactions",
                  "summary": "AED 50B", "date": "2026-11-28"}]
    s = web.parse_xml(SITEMAP)
    assert s[0]["title"] == "Sobha opens sales in Hartland 2" and s[0]["date"] == "2026-11-28"
    assert s[1]["title"] == "plain slug without title"


def test_section_html():
    items, feed = web.parse_section_html(
        HTML.replace("<head>", '<head><link rel="alternate" type="application/rss+xml" href="/rss/property">'),
        "https://www.khaleejtimes.com/business/realty")
    assert feed == "https://www.khaleejtimes.com/rss/property"
    urls = [i["url"] for i in items]
    assert "https://www.khaleejtimes.com/business/property/dubai-rents-rise-in-jvc-and-dubai-south-1.500300" in urls
    assert all("other.com" not in u and "about-us" not in u for u in urls)


def test_general_filter():
    assert web.keep({"title": "Emaar launches tower"}, True)
    assert not web.keep({"title": "Football results"}, True)
    assert web.keep({"title": "Football results"}, False)
    assert web.keep({"title": "Новые правила аренды в Дубае"}, True)


def test_load_sources(tmp_cfg, monkeypatch, tmp_path):
    f = tmp_path / "sources.txt"
    f.write_text("# c\ntg reellydxb # comment\ntg wamnews_en general\nweb gn https://gulfnews.com/x general\n", "utf-8")
    monkeypatch.setattr(type(tmp_cfg), "sources_path", property(lambda self: f))
    monkeypatch.setattr(tmp_cfg, "news_channels", ["reellydxb", "extra"])
    s = news.load_sources()
    assert [x["name"] for x in s] == ["reellydxb", "wamnews_en", "gn", "extra"]
    assert s[1]["general"] and s[2]["url"] == "https://gulfnews.com/x"


def test_collect_web_only_new(tmp_cfg, monkeypatch, tmp_path):
    f = tmp_path / "sources.txt"
    f.write_text("web gn https://gulfnews.com/rss general\n", "utf-8")
    monkeypatch.setattr(type(tmp_cfg), "sources_path", property(lambda self: f))
    monkeypatch.setattr(tmp_cfg, "news_channels", [])
    feed = {"items": web.parse_xml(RSS)}
    monkeypatch.setattr(web, "fetch", lambda url: [dict(i) for i in feed["items"]])
    monkeypatch.setattr(web, "today", lambda: "2026-11-29")
    monkeypatch.setattr(web, "article_summary", lambda url: ("", ""))
    import fu.news as n
    from datetime import datetime as real
    class FakeDT(real):
        @classmethod
        def now(cls, tz=None):
            return real(2026, 11, 29, 8, 0)
    monkeypatch.setattr(n, "datetime", FakeDT)
    calls = []

    def fake_tag(posts, chunk=12):
        calls.append([p["text"] for p in posts])
        return [{**p, "relevant": True, "summary": "Emaar new tower", "kind": "launch", "areas": ["Dubai Creek Harbour"],
                 "developers": ["Emaar"], "types": ["1BR"], "budget_min_aed": 1600000, "budget_max_aed": 0} for p in posts]
    monkeypatch.setattr(n, "tag_posts", fake_tag)
    r1 = news.collect()
    assert r1["fetched"] == 1 and r1["relevant"] == 1  # футбол отсеян фильтром general
    assert "Emaar launches" in json.dumps(calls)
    r2 = news.collect()
    assert r2["fetched"] == 0  # второй раз — ничего нового
    cands = news.candidates_for({"area": "Dubai Creek Harbour", "property_type": "1BR"})
    assert cands and cands[0]["url"].startswith("https://gulfnews.com/a/emaar")


def test_tg_untagged_posts_are_retried(tmp_cfg, monkeypatch, tmp_path):
    f = tmp_path / "sources.txt"
    f.write_text("tg ee\n", "utf-8")
    monkeypatch.setattr(type(tmp_cfg), "sources_path", property(lambda self: f))
    monkeypatch.setattr(tmp_cfg, "news_channels", [])
    import fu.news as n
    posts = [{"id": f"ee/{i}", "post_id": i, "channel": "ee", "date": "2026-11-28",
              "url": f"https://t.me/ee/{i}", "text": f"post {i}"} for i in (10, 11, 12)]
    asked = []
    monkeypatch.setattr(n, "fetch_channel", lambda ch, since, max_pages=5: [p for p in posts if p["post_id"] > since])
    state = {"skip": {"ee/11"}}

    def fake_tag(ps, chunk=8):
        asked.append([p["post_id"] for p in ps])
        return [{**p, "relevant": False, "summary": "", "kind": "other", "areas": [], "developers": [], "types": [],
                 "budget_min_aed": 0, "budget_max_aed": 0} for p in ps if p["id"] not in state["skip"]]
    monkeypatch.setattr(n, "tag_posts", fake_tag)
    r = news.collect()
    assert r["untagged"] == 1
    news.collect()                      # 11 не разметился — начинаем снова с него
    assert asked[1] == [11, 12]
    state["skip"] = set()
    news.collect()
    assert asked[2] == [11, 12]
    news.collect()
    assert len(asked) == 3              # всё размечено — канал прочитан до конца


def test_tg_gives_up_after_three_failures(tmp_cfg, monkeypatch, tmp_path):
    f = tmp_path / "sources.txt"
    f.write_text("tg ee\n", "utf-8")
    monkeypatch.setattr(type(tmp_cfg), "sources_path", property(lambda self: f))
    monkeypatch.setattr(tmp_cfg, "news_channels", [])
    import fu.news as n
    posts = [{"id": "ee/5", "post_id": 5, "channel": "ee", "date": "2026-11-28", "url": "u", "text": "t"}]
    calls = []
    monkeypatch.setattr(n, "fetch_channel", lambda ch, since, max_pages=5: [p for p in posts if p["post_id"] > since])
    monkeypatch.setattr(n, "tag_posts", lambda ps, chunk=8: calls.append(1) or [])
    for _ in range(5):
        news.collect()
    assert len(calls) == 3              # третья неудача — пост отпускаем, канал не застревает


def test_failing_source_quarantined(tmp_cfg, monkeypatch, tmp_path):
    f = tmp_path / "sources.txt"
    f.write_text("web bad https://example.com/x\n", "utf-8")
    monkeypatch.setattr(type(tmp_cfg), "sources_path", property(lambda self: f))
    monkeypatch.setattr(tmp_cfg, "news_channels", [])
    calls = []

    def boom(url):
        calls.append(url)
        raise RuntimeError("403 Forbidden")
    monkeypatch.setattr(web, "fetch", boom)
    r1, r2, r3, r4 = news.collect(), news.collect(), news.collect(), news.collect()
    assert len(r1["errors"]) == 1 and r2["errors"] == []          # о повторе молчим
    assert "отключён до" in r3["errors"][0]
    assert len(calls) == 3 and r4["errors"] == []                 # 4-й запуск — источник пропущен


def test_google_news_rss_item_skips_article_fetch(tmp_cfg, monkeypatch):
    rss = b"""<?xml version="1.0"?><rss><channel><item><title>Emaar unveils tower - Arabian Business</title>
<link>https://news.google.com/rss/articles/CBMi123</link><pubDate>Sat, 28 Nov 2026 10:00:00 GMT</pubDate>
<description>&lt;a href="x"&gt;Emaar unveils tower&lt;/a&gt;</description></item></channel></rss>"""
    monkeypatch.setattr(web, "fetch", lambda url: web.parse_xml(rss))
    monkeypatch.setattr(web, "article_summary", lambda url: (_ for _ in ()).throw(AssertionError("не должен ходить")))
    out = news.fetch_web_source({"name": "ab", "url": "https://news.google.com/rss/search?q=x", "general": False},
                                max_age_days=100000)
    assert out and out[0]["text"].startswith("Emaar unveils tower")
