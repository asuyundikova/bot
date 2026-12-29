import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "samana"))
import obg_avail as oa  # noqa: E402

ME, SAMANA = 111, -1005


def snap(units):
    by = {}
    for k, (proj, beds, price) in units.items():
        by.setdefault(proj, 0)
        by[proj] += 1
    return {"date": "29 DECEMBER 2026", "projects": [{"name": p, "location": "Loc", "emirate": "Dubai", "count": n}
                                                      for p, n in by.items()],
            "units": {k: {"project": p, "beds": b, "price": pr, "size": 900} for k, (p, b, pr) in units.items()}}


def setup(tmp_path, monkeypatch, units):
    monkeypatch.setattr(oa, "STATE", tmp_path / "s.json")
    monkeypatch.setattr(oa, "GROUPS", tmp_path / "g.json")
    monkeypatch.setattr(oa, "fetch", lambda: snap(units))
    monkeypatch.setattr(oa.time, "sleep", lambda s: None)
    sent = []

    def api(tok, method, http_timeout=30, **p):
        sent.append((method, p))
        return {"ok": True}
    return api, sent


def test_draft_then_publish_only_to_obg_groups(tmp_path, monkeypatch):
    units = {"A-1": ("Alpha", "1 BR", 1_000_000.0), "A-2": ("Alpha", "2 BR", 2_000_000.0)}
    api, sent = setup(tmp_path, monkeypatch, units)
    for cid, title in ((-1, "OBG - Livrichy"), (-2, "One Broker Group x Excel"), (-3, "Family"), (SAMANA, "SAMANA | OBG test")):
        oa.remember_chat({"id": cid, "type": "supergroup", "title": title})
    ten = datetime(2026, 12, 29, 10, 5, tzinfo=oa.DUBAI)
    assert oa.tick(api, "t", ME, skip=(SAMANA,), now=datetime(2026, 12, 29, 9, 0, tzinfo=oa.DUBAI)) is None
    assert oa.tick(api, "t", ME, skip=(SAMANA,), now=ten) == "draft"
    assert all(p["chat_id"] == ME for _, p in sent)                       # до кнопки — только Аиде
    assert "Опубликовать в 2 групп" in str(sent[-1][1]["reply_markup"]) and "from AED 1M" in sent[-1][1]["text"]
    assert oa.tick(api, "t", ME, skip=(SAMANA,), now=ten) is None           # один раз в день
    assert oa.callback(api, "t", {"id": "1", "data": "obg:post", "from": {"id": 999}}, ME, skip=(SAMANA,)) is None
    sent.clear()
    assert oa.callback(api, "t", {"id": "1", "data": "obg:post", "from": {"id": ME}, "message": {"message_id": 5}},
                       ME, skip=(SAMANA,)) == "posted"
    posted = sorted(p["chat_id"] for m, p in sent if m == "sendMessage" and p["chat_id"] != ME)
    assert posted == [-2, -1]
    # на следующий день: один юнит продан, один подорожал, один новый
    units2 = {"A-2": ("Alpha", "2 BR", 2_100_000.0), "A-3": ("Alpha", "3 BR", 3_000_000.0)}
    monkeypatch.setattr(oa, "fetch", lambda: snap(units2))
    sent.clear()
    assert oa.tick(api, "t", ME, skip=(SAMANA,), now=datetime(2026, 12, 30, 10, 5, tzinfo=oa.DUBAI)) == "draft"
    body = sent[-1][1]["text"]
    assert "New:</b> A-3" in body and "Sold / off the list:</b> A-1" in body and "A-2 AED 2M → 2.1M" in body
    # без изменений — тишина; в воскресенье — тишина
    oa.callback(api, "t", {"id": "2", "data": "obg:post", "from": {"id": ME}, "message": {"message_id": 6}}, ME, skip=(SAMANA,))
    assert oa.tick(api, "t", ME, now=datetime(2026, 12, 31, 10, 5, tzinfo=oa.DUBAI)) == "same"
    assert oa.tick(api, "t", ME, now=datetime(2027, 1, 3, 10, 5, tzinfo=oa.DUBAI)) is None


def test_no_groups_and_left_group(tmp_path, monkeypatch):
    api, sent = setup(tmp_path, monkeypatch, {"A-1": ("Alpha", "1 BR", 1_000_000.0)})
    oa.remember_chat({"id": -1, "type": "group", "title": "OBG - X"})
    oa.remember_chat({"id": -1, "type": "group", "title": "OBG - X"}, member=False)
    assert oa.obg_groups() == []
    assert oa.tick(api, "t", ME, now=datetime(2026, 12, 29, 10, 5, tzinfo=oa.DUBAI)) == "draft"
    assert "reply_markup" not in sent[-1][1] and "Добавь меня" in sent[-2][1]["text"]
