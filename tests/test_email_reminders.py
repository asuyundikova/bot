"""Письмо лиду без WhatsApp (показ с фото, отправка только после «Да») и напоминания с кнопкой."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from fu import assistant, crm, email_draft, llm, reminders, tg

DXB = ZoneInfo("Asia/Dubai")


@pytest.fixture
def env(tmp_cfg, monkeypatch):
    sent, api = [], []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append((text, buttons)) or {"message_id": 1})
    monkeypatch.setattr(tg, "api", lambda method, **kw: api.append((method, kw)))
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    calls = []

    def fake_call(short, args=None, timeout=180):
        calls.append((short, args))
        if short == "get_lead":
            return {"lead_id": "L1", "name": "Hans", "email": "hans@example.com", "country_code": "+49",
                    "developer_site": "OHANA", "project": "ohanaaljurf", "status": "New Lead", "timeline": []}
        if short == "preview_email":
            return {"to": "hans@example.com", "subject": args["subject"], "text": args["message"] + "\n--\nAida, Samana"}
        return {"ok": True}
    monkeypatch.setattr(crm, "call", fake_call)
    monkeypatch.setattr(llm, "ask_json", lambda p, s, **k: {"lang": "en", "variants": [
        {"angle": f"подход {i}", "subject": f"3 villas near Al Jurf that fit your brief v{i}",
         "message": "Hi Hans,\n\nOption 1 …\n\nKind regards,",
         "images": [{"url": "https://img.example.com/1.jpg", "caption": "Ohana Al Jurf"}]} for i in (1, 2, 3)]})
    return sent, api, calls


def test_draft_show_confirm_send(env, monkeypatch):
    sent, api, calls = env
    ids = email_draft.draft("L1")
    assert len(ids) == 3
    from fu import telegraph
    pages = []
    monkeypatch.setattr(telegraph, "page", lambda title, text, imgs: pages.append(imgs) or f"https://telegra.ph/x-{len(pages)}")
    email_draft.show_menu(ids)
    menu_text, menu_btn = sent[-1]
    assert "подход 2" in menu_text
    assert [b["url"] for b in menu_btn[0]] == ["https://telegra.ph/x-1", "https://telegra.ph/x-2", "https://telegra.ph/x-3"]
    assert [b["callback_data"] for b in menu_btn[1]] == [f"em:send:{i}" for i in ids]
    assert pages[0][0]["url"] == "https://img.example.com/1.jpg"
    eid = ids[0]
    email_draft.show(eid)
    assert api[0][0] == "sendMediaGroup" and api[0][1]["media"][0]["media"] == "https://img.example.com/1.jpg"
    text, buttons = sent[-1]
    assert "3 villas near Al Jurf" in text and buttons[0][0]["callback_data"] == f"em:send:{eid}"
    assert not any(c[0] == "send_email" for c in calls)
    email_draft.confirm(eid)  # шаг 1: как уйдёт, с подписью
    assert "Aida, Samana" in sent[-1][0] and sent[-1][1][0][0]["callback_data"] == f"em:yes:{eid}"
    assert not any(c[0] == "send_email" for c in calls)
    assert email_draft.send(eid).startswith("✅")  # шаг 2
    assert [c for c in calls if c[0] == "send_email"][0][1]["lead_id"] == "L1"
    assert email_draft.send(eid) == "Уже отправлено"  # второй раз не уходит
    assert len([c for c in calls if c[0] == "send_email"]) == 1


def test_no_email_in_crm(env, monkeypatch):
    monkeypatch.setattr(crm, "call", lambda s, a=None, timeout=180: {"lead_id": "L2", "name": "X", "email": ""})
    with pytest.raises(RuntimeError, match="нет email"):
        email_draft.draft("L2")


def test_agents_cannot_send_email(tmp_cfg, monkeypatch):
    monkeypatch.setattr(tmp_cfg, "crm_enabled", True)
    allowed, disallowed = assistant._tools()
    assert "mcp__westcore__send_email" in disallowed and "mcp__westcore__send_email" not in allowed
    assert "mcp__westcore__preview_email" in allowed


def test_reminder_button_flow(env, monkeypatch):
    sent, _, _ = env
    r = reminders.add("Группы агентств", "Возвращаемся к группам", datetime(2026, 12, 2, 10, 0, tzinfo=DXB))
    assert reminders.tick(datetime(2026, 12, 2, 9, 59, tzinfo=DXB)) == 0
    assert reminders.tick(datetime(2026, 12, 2, 10, 0, tzinfo=DXB)) == 1
    text, buttons = sent[-1]
    assert "Группы агентств" in text and buttons[0][0] == {"text": "↩️ Вернуться к этому", "callback_data": f"rm:go:{r['id']}"}
    assert reminders.tick(datetime(2026, 12, 2, 11, 0, tzinfo=DXB)) == 0  # не повторяется
    got = []
    monkeypatch.setattr(assistant, "handle", lambda t: got.append(t))
    from fu import bot
    bot.handle({"update_id": 1, "callback_query": {"id": "q", "from": {"id": 1}, "data": f"rm:go:{r['id']}",
                                                   "message": {"chat": {"id": 1}, "message_id": 1}}})
    assert got == ["Возвращаемся к группам"]


def test_park_regroup_job(env):
    from fu import jobs
    res = jobs.run(["park_regroup"])
    assert res[0].startswith("✅ Напоминание про группы")
    assert reminders._all()[0]["title"].startswith("Вернуться в группы")


def test_telegraph_nodes():
    from fu import telegraph
    n = telegraph.nodes("Hi James,\n\nOption 1: Maserati Island\nhttps://x.example/brochure.pdf\n\nKind regards,",
                        [{"url": "https://img/1.jpg", "caption": "Pool"}])
    assert n[0]["tag"] == "figure" and n[0]["children"][0]["attrs"]["src"] == "https://img/1.jpg"
    assert n[2]["children"][2] == {"tag": "a", "attrs": {"href": "https://x.example/brochure.pdf"},
                                   "children": ["https://x.example/brochure.pdf"]}


def test_no_system_noise_in_chat(tmp_cfg, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "send", lambda *a, **k: sent.append(a))
    tg.system("backup: push failed")
    assert not sent and "backup: push failed" in (tmp_cfg.data_dir / "system.log").read_text(encoding="utf-8")


def test_repost_and_clean(tmp_cfg, monkeypatch):
    from fu import chatclean, db, queue
    sent, api = [], []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append(text) or {"message_id": 99})
    monkeypatch.setattr(tg, "api", lambda method, **kw: api.append((method, kw)) or True)
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    with db.conn() as c:
        c.execute("INSERT INTO cards(batch,key,name,phone,text) VALUES('w','k1','Олег','971500000001','Привет, Олег')")
        c.execute("INSERT INTO cards(batch,key,name,phone,text,status) VALUES('w','k2','Ира','971500000002','x','sent')")
    n = chatclean.repost_cards()
    assert n["followup"] == 1 and any("Привет, Олег" in t for t in sent)
    assert queue.get_card(1)["tg_message_id"] == 99
    assert chatclean.clean_recent(250, depth=250) == 250
    assert api[0][0] == "deleteMessages" and len(api[0][1]["message_ids"]) == 100
