import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "samana"))
import obg_topics as ot  # noqa: E402

ME = 111
PAGE = """<html><head><title>Alpha Tower Marina by Dev | Price</title>
<meta name="description" content="Alpha Tower is an off-plan development."></head><body>
<a>Back</a><a>Projects</a><span>/</span><h1>Alpha Tower</h1>
<div>Price from</div><div>AED 1.5M</div><div>Unit mix</div><div>1BR &amp; 2BR</div><div>Handover</div><div>Q4 2028</div>
<div>Payment plan</div><div>40:60</div><div>Service charge</div><div>—</div><div>Status</div><div>%s</div>
<div>Developer</div><div>Dev</div><div>Community</div><div>Marina</div>
<img src="/api/public/cover/%s?v=1&amp;w=800"></body></html>"""


def make(tmp_path, monkeypatch, admin=True):
    monkeypatch.setattr(ot, "STATE", tmp_path / "t.json")
    monkeypatch.setattr(ot.time, "sleep", lambda s: None)
    monkeypatch.setattr(ot, "KEEP", {"alpha", "beta"})
    monkeypatch.setattr(ot, "COLLECTIONS", [])
    monkeypatch.setattr(ot, "slugs", lambda: ["beta", "alpha"])
    monkeypatch.setattr(ot, "_get", lambda path: PAGE % (("Sold Out", "beta") if "beta" in path else ("Selling", "alpha")))
    calls, state = [], {"admin": admin, "n": 10}

    def api(tok, method, http_timeout=30, **p):
        calls.append((method, p))
        if method == "getChat":
            return {"ok": True, "result": {"id": -100, "is_forum": True}}
        if method == "getMe":
            return {"ok": True, "result": {"id": 7}}
        if method == "getChatMember":
            return {"ok": True, "result": {"status": "administrator" if state["admin"] else "member",
                                           "can_manage_topics": state["admin"]}}
        if method == "createForumTopic":
            state["n"] += 1
            return {"ok": True, "result": {"message_thread_id": state["n"]}}
        return {"ok": True}
    return api, calls, state


def test_parse_and_card():
    p = ot.parse("alpha", PAGE % ("Selling", "alpha"))
    assert p["name"] == "Alpha Tower" and p["facts"]["Price from"] == "AED 1.5M" and "Service charge" not in p["facts"]
    c = ot.card(p)
    assert "Units: <b>1BR &amp; 2BR</b>" in c and "/projects/alpha" in c and p["cover"] == "/api/public/cover/alpha?v=1&w=800"


def test_builds_topics_selling_first(tmp_path, monkeypatch):
    api, calls, _ = make(tmp_path, monkeypatch)
    steps = [ot.tick(api, "t", ME, now=1000.0) for _ in range(6)]
    assert steps == ["avail", "topic", "topic", "done", None, None]
    names = [p["name"] for m, p in calls if m == "createForumTopic"]
    assert names[0] == "📋 Availability" and len(names) == 3
    photos = [p["photo"] for m, p in calls if m == "sendPhoto"]
    assert photos[0].endswith("/cover/alpha?v=1&w=800") and "beta" in photos[1]        # Selling идёт первым
    assert ot.avail_target() == (-100, 11)
    assert any(m == "sendMessage" and p["chat_id"] == ME and "готова" in p["text"] for m, p in calls)


def test_waits_for_rights(tmp_path, monkeypatch):
    api, calls, state = make(tmp_path, monkeypatch, admin=False)
    assert ot.tick(api, "t", ME, now=1000.0) == "wait"
    assert ot.tick(api, "t", ME, now=1500.0) is None                     # не дёргает раньше часа
    assert ot.tick(api, "t", ME, now=5000.0) == "wait"
    assert sum(1 for m, p in calls if m == "sendMessage") == 1           # одно предупреждение, не каждый час
    assert not any(m == "createForumTopic" for m, _ in calls)
    state["admin"] = True
    assert ot.tick(api, "t", ME, now=9000.0) == "avail"


def test_old_projects_are_removed(tmp_path, monkeypatch):
    api, calls, _ = make(tmp_path, monkeypatch)
    while ot.tick(api, "t", ME, now=1000.0):
        pass
    monkeypatch.setattr(ot, "KEEP", {"alpha"})                 # beta is an old project now
    assert ot.tick(api, "t", ME, now=2000.0) == "prune"
    assert ot.tick(api, "t", ME, now=2000.0) is None
    deleted = [p["message_thread_id"] for m, p in calls if m == "deleteForumTopic"]
    assert len(deleted) == 1 and "beta" not in ot._load()["topics"] and "alpha" in ot._load()["topics"]
    assert any(m == "sendMessage" and "старых проектов — 1" in p["text"] for m, p in calls)


def test_old_projects_go_into_shared_topics(tmp_path, monkeypatch):
    api, calls, _ = make(tmp_path, monkeypatch)
    monkeypatch.setattr(ot, "KEEP", {"alpha"})
    monkeypatch.setattr(ot, "slugs", lambda: ["alpha"])
    monkeypatch.setattr(ot, "COLLECTIONS", [("sold", "Sold Out Projects", ["beta"])])
    steps = []
    while (r := ot.tick(api, "t", ME, now=1000.0)):
        steps.append(r)
    assert steps == ["avail", "topic", "collection", "card", "done"]
    st = ot._load()
    assert list(st["topics"]) == ["alpha"] and st["posted"] == {"beta": "sold"}
    beta = [p for m, p in calls if m == "sendPhoto" and "beta" in p["photo"]]
    assert beta and beta[0]["message_thread_id"] == st["collections"]["sold"]
