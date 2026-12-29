import json

from fu import obg_restyle as r


def test_match():
    assert r.match("UNO LUXE - Al Marjan, RAK") == "uno-luxe-almarjanisland"
    assert r.match("W RESIDENCES - Al Marjan") == "w-hotel-and-residences-al-marjan-island"
    assert r.match("JW MARRIOTT RESIDENCES - Al Marjan") == "jw-marriott-residences"
    assert r.match("THE LX - Arjan, Offices") == "the-lx"
    assert r.match("VELOR - Downtown") is None
    assert r.match("ONE RESIDENCE - Downtown") is None


def test_run(tmp_path, monkeypatch):
    topics = tmp_path / "t.json"
    topics.write_text(json.dumps({"chat_id": -1, "topics": {"uno-luxe-almarjanisland": 5, "the-lx": 6},
                                  "collections": {"ready": 7}, "avail_thread": 3}))
    monkeypatch.setattr(r, "TOPICS", topics)
    monkeypatch.setattr(r, "LAST", tmp_path / "last.json")
    monkeypatch.setattr(r, "_token", lambda: "x")
    old = {10: ("UNO LUXE - Al Marjan, RAK", "H"), 11: ("VELOR - Downtown", "H"), 12: ("Latest Availabilities", "A"),
           13: ("THE LX - Arjan, Offices", "H")}
    calls = []

    def api(method, d):
        calls.append((method, d))
        t = d.get("message_thread_id")
        if method == "reopenForumTopic":
            return {"ok": False, "description": "Bad Request: TOPIC_NOT_MODIFIED" if t in old else "Bad Request: x"}
        if method == "sendMessage":
            return {"ok": True, "result": {"message_id": 99, "message_thread_id": t, "reply_to_message": {
                "forum_topic_created": {"name": old[t][0], "icon_custom_emoji_id": old[t][1]}}}}
        if method == "getForumTopicIconStickers":
            return {"ok": True, "result": [{"emoji": "💼", "custom_emoji_id": "C"}]}
        return {"ok": True, "result": True}
    out = r.run(api=api, pause=0, top=15)
    assert out["renamed"] == 2 and not out["failed"]
    assert sorted(out["deleted"]) == ["THE LX - Arjan, Offices", "UNO LUXE - Al Marjan, RAK", "VELOR - Downtown"]
    assert out["kept"] == ["Latest Availabilities"]
    edits = {d["message_thread_id"]: d for m, d in calls if m == "editForumTopic"}
    assert edits[5]["name"] == "UNO LUXE - Al Marjan, RAK" and edits[5]["icon_custom_emoji_id"] == "H"
    assert edits[6]["icon_custom_emoji_id"] == "C"
    assert {d["message_thread_id"] for m, d in calls if m == "deleteForumTopic"} == {10, 11, 13}
    assert not any(d.get("message_thread_id") in (3, 5, 6, 7) for m, d in calls if m in ("reopenForumTopic", "deleteForumTopic"))
    calls.clear()
    out = r.run(api=api, pause=0, top=15, only_delete=["latest availabilities"])
    assert out["deleted"] == ["Latest Availabilities"]
    assert [d["message_thread_id"] for m, d in calls if m == "deleteForumTopic"] == [12]
    assert not any(m == "editForumTopic" for m, d in calls)
