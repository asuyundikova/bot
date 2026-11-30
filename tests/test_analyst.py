"""Аналитик: база знаний (источник и дата у каждой цифры), формат ответа по клиенту, переключатель подбора."""
import json

import pytest

from fu import assistant, db, kb, tg


@pytest.fixture
def sent(tmp_cfg, monkeypatch):
    out = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: out.append((text, buttons)) or {"message_id": 1})
    monkeypatch.setattr(tg, "api", lambda *a, **kw: None)
    return out


def F(v, src="https://dubailand.gov.ae/x", d="2026-11-01"):
    return {"value": v, "source": src, "date": d}


NODATA = {"value": kb.NO_DATA, "source": "", "date": ""}


def test_schema_every_field_has_source_and_date():
    proj = kb.AREA_SCHEMA["properties"]["projects"]["items"]["properties"]
    assert proj["price_psf"]["required"] == ["value", "source", "date"]
    assert "as_employer" in kb.DEVELOPER_SCHEMA["properties"]["developer"]["properties"]


def test_save_keeps_sourced_value_over_no_data(tmp_cfg):
    kb.save("developers", {"name": "Samana", "track_record": F("12 сдано"), "payment_plans": NODATA})
    kb.save("developers", {"name": "Samana", "track_record": NODATA, "payment_plans": F("1% в месяц")})
    card = json.loads((kb.kb_dir() / "developers" / "samana.json").read_text(encoding="utf-8"))
    assert card["track_record"]["value"] == "12 сдано"          # «нет данных» не затирает найденное
    assert card["payment_plans"]["value"] == "1% в месяц"
    assert kb.empty_fields({"a": NODATA, "b": F("x"), "c": {"value": "y", "source": "", "date": ""}}) == ["a", "c"]


def test_wave_resumes_and_reports(tmp_cfg, monkeypatch):
    calls = []

    def fake(prompt, schema):
        calls.append(prompt[:40])
        if "застройщика" in prompt and "района" not in prompt:
            return {"developer": {"name": "Tarrad", **{k: NODATA for k in kb.DEVELOPER_FIELDS}}}
        if "JVT" in prompt:
            raise RuntimeError("timeout")
        return {"area": {"name": "JVC", **{k: F("x") for k in kb.AREA_FIELDS}},
                "developers": [{"name": "Binghatti", **{k: F("x") for k in kb.DEVELOPER_FIELDS}}],
                "projects": [{"name": "Binghatti Hills", "developer": "Binghatti", **{k: F("x") for k in kb.PROJECT_FIELDS}}]}
    monkeypatch.setattr(kb, "_research", fake)
    monkeypatch.setattr(kb, "WAVES", {1: ["JVC", "JVT"]})
    monkeypatch.setattr(kb, "KEY_DEVELOPERS", ["Tarrad"])
    notes = []
    r = kb.run_wave(1, notify=notes.append)
    assert r["areas"]["count"] == 1 and r["projects"]["count"] == 1 and r["developers"]["count"] == 2
    assert any("JVT не собрался" in n for n in notes)
    n_before = len(calls)
    kb.run_wave(1)
    assert len(calls) == n_before + 1  # повторно — только упавший JVT


def test_client_answer_render(sent):
    assistant.render({"mode": "client", "answer": "1BR за 700–800k есть в JVC и Arjan.\n1. …",
                      "whatsapp_text": "Hi! Good news: 1BRs within your budget exist in JVC. Want the top two?",
                      "sources": [{"title": "DXB Interact JVC", "url": "https://dxbinteract.com/jvc", "date": "2026-11-28"}],
                      "actions": []})
    (t1, b1), (t2, b2) = sent[-2], sent[-1]
    assert "1BR за 700–800k" in t1
    assert "<code>Hi! Good news" in t2
    flat = [b.get("callback_data") or "copy" for r in b2 for b in r]
    assert flat == ["copy", "rw:short:1", "rw:long:1", "rw:ru:1", "src:1"]
    assert "dxbinteract.com/jvc" in assistant.sources_text(1)


def test_pick_mode_switch(sent):
    assert "ВЕСЬ РЫНОК" in assistant.system_prompt()
    assistant.apply([{"type": "set_pick_mode", "pick_mode": "samana"}])
    assert "SAMANA" in assistant.system_prompt() and "Samana" in sent[-1][0]


def test_web_tools_allowed_without_approval(tmp_cfg):
    allowed, _ = assistant._tools()
    assert "WebSearch" in allowed and "WebFetch" in allowed and "Bash" not in allowed


def test_buttons_route(sent, tmp_cfg, monkeypatch):
    from fu import bot
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    got = []
    monkeypatch.setattr(assistant, "handle", lambda text: got.append(text))
    db.kv_set("answer:7", {"wa": "Hi there, long text", "sources": []})
    cq = {"update_id": 1, "callback_query": {"id": "q", "from": {"id": 1}, "data": "rw:short:7",
                                             "message": {"chat": {"id": 1}, "message_id": 1}}}
    bot.handle(cq)
    assert "короче" in got[0] and "Hi there, long text" in got[0]
