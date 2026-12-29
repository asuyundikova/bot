"""Помощник: пауза на «дописывает», отмена если Аида ответила, инструменты, двойное подтверждение отправки."""
import json

import pytest

from fu import copilot, db, llm, tg, wa_live
from fu.store import get_store

RES = {"summary": "Ищет 2BR в Hartland для жизни", "stage": "qualifying",
       "needs": {"budget": "2.5M AED", "areas": "Sobha Hartland", "unit_types": "2BR", "purpose": "живёт сам",
                 "timeline": "Q1", "payment": "", "must_have": "", "other": ""},
       "missing": ["сроки сдачи"], "options": [{"project": "Hartland 2 Tower", "developer": "Sobha", "area": "MBR City",
       "unit": "2BR 1,250 sqft", "price": "AED 2.4M", "payment_plan": "60/40", "handover": "Q4 2028", "why": "в бюджете",
       "source": "reelly"}], "reply": "Олег, нашла 2BR в Hartland 2 за 2.4M. Когда удобно созвониться?",
       "reply_alt": "Олег, а сроки сдачи важны?", "next_questions": ["сроки"], "crm_note": "Wants 2BR Hartland", "flags": []}


@pytest.fixture
def env(tmp_cfg, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append((text, buttons)) or {"message_id": len(sent)})
    monkeypatch.setattr(tg, "edit", lambda mid, text, buttons=None, **kw: sent.append(("EDIT:" + text, buttons)))
    monkeypatch.setattr(tmp_cfg, "reelly_server", "mcp__reelly")
    monkeypatch.setattr(tmp_cfg, "copilot_mode", "auto")
    calls = []

    def fake(prompt, schema, **kw):
        calls.append((prompt, kw))
        return RES
    monkeypatch.setattr(llm, "ask_json", fake)
    get_store().upsert_many([{"key": "971500000010", "phone": "971500000010", "name": "Олег", "status": "active"}])
    return sent, calls


def test_analyze_uses_reelly_and_posts_card(env, tmp_cfg):
    sent, calls = env
    copilot.run_and_post("971500000010", "reply")
    prompt, kw = calls[0]
    assert kw["allowed_tools"] == ["mcp__reelly"] and kw["model"] == tmp_cfg.copilot_model
    assert "Reelly" in prompt and "Олег" in prompt
    text, buttons = sent[-1]
    assert "Hartland 2 Tower" in text and "2.4M" in text and "Когда удобно" in text
    flat = [b.get("callback_data") or b.get("url") for r in buttons for b in r]
    assert flat[0].startswith("https://wa.me/971500000010?text=")
    assert not any(str(x).startswith("x:send") for x in flat)  # отправка выключена по умолчанию


def test_crm_write_tools_never_allowed(env, tmp_cfg, monkeypatch):
    monkeypatch.setattr(tmp_cfg, "crm_enabled", True)
    allowed, disallowed = copilot._tools()
    assert "mcp__westcore__get_lead" in allowed
    assert not any(t.endswith(("add_note", "set_status", "send_email", "delete_lead")) for t in allowed)
    assert "mcp__westcore__send_email" in disallowed


def test_double_confirmation_and_outbox(env, tmp_cfg, monkeypatch):
    sent, _ = env
    monkeypatch.setattr(tmp_cfg, "wa_send", True)
    copilot.run_and_post("971500000010", "reply")
    d = copilot.get(1)
    assert any(b.get("callback_data") == "x:send:1" for r in copilot.buttons(d) for b in r)
    from fu import bot
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    monkeypatch.setattr(tg, "api", lambda *a, **k: None)
    cq = lambda data: {"update_id": 9, "callback_query": {"id": "q", "from": {"id": 1}, "data": data,
                                                         "message": {"chat": {"id": 1}, "message_id": 1}}}
    bot.handle(cq("x:send:1"))
    outbox = tmp_cfg.data_dir / "wa" / "outbox.jsonl"
    assert not outbox.exists()  # первое нажатие — только вопрос
    assert "Отправить этот текст" in sent[-1][0]
    bot.handle(cq("x:yes:1"))
    rec = json.loads(outbox.read_text(encoding="utf-8").strip())
    assert rec["phone"] == "971500000010" and rec["text"] == RES["reply"] and rec["ref"] == "cp1"
    assert copilot.get(1)["status"] == "queued"
    copilot.on_sent("cp1", True)
    assert copilot.get(1)["status"] == "sent"


def test_schedule_waits_and_cancels(env, tmp_cfg, monkeypatch):
    started = []
    monkeypatch.setattr(copilot, "start_bg", lambda key, mode="reply", extra="", lead=None: started.append(key))
    copilot.schedule("971500000010", "Здравствуйте, ищу двушку в Hartland", 1000)
    assert copilot.tick(now=1000 + 30) == []  # ещё дописывает
    assert copilot.tick(now=1000 + tmp_cfg.copilot_delay + 1) == ["971500000010"]
    copilot.schedule("971500000010", "А ещё вопрос по оплате?", 5000)
    copilot.cancel_if_answered("971500000010")  # Аида ответила сама
    assert copilot.tick(now=9999) == []
    copilot.schedule("971500000011", "ок", 1000)
    assert copilot.tick(now=9999) == []  # «ок» не разбираем


def test_incoming_message_schedules_via_bridge(env, tmp_cfg, monkeypatch):
    from datetime import datetime
    now = datetime.now().timestamp()
    p = tmp_cfg.data_dir / "wa"
    p.mkdir(parents=True, exist_ok=True)
    (p / "events.jsonl").write_text(json.dumps({"t": "msg", "kind": "live", "id": "Z1", "jid": "971500000010@s.whatsapp.net",
        "phone": "971500000010", "fromMe": False, "ts": now, "name": "Oleg", "text": "Есть что-то в JVC до 1М?"}) + "\n")
    wa_live.ingest(now=now)
    assert "971500000010" in db.kv_get("copilot_due", {})
    (p / "events.jsonl").open("a").write(json.dumps({"t": "sent", "ref": "cp77", "ok": False, "error": "x"}) + "\n")
    wa_live.ingest(now=now)  # неизвестный ref не роняет приём


def test_worth_analyzing():
    assert not copilot.worth_analyzing("Спасибо!")
    assert copilot.worth_analyzing("Сколько стоит?")
    assert copilot.worth_analyzing("Interested in 2 bed apartments")


def test_reply_is_copyable_alone(env):
    sent, _ = env
    copilot.run_and_post("971500000010", "reply")
    text, buttons = sent[-1]
    assert f"<code>{RES['reply']}</code>" in text  # отдельный блок — копируется только он
    copy = [b for r in buttons for b in r if "copy_text" in b]
    assert copy and copy[0]["copy_text"]["text"] == RES["reply"]


def test_long_card_keeps_reply_block(env):
    d = {"id": 1, "key": "k", "phone": "1", "status": "draft", "reply": "Ответ " * 30,
         "res": {**RES, "summary": "x" * 5000}}
    t = copilot.card_text(d)
    assert len(t) <= 4000 and t.endswith("</code>") and "<code>" in t
    from fu import tg
    assert tg.copy_button("я" * 300) == []  # длиннее лимита Telegram — только блок


def test_manual_message_makes_card_and_never_sends_itself(env, tmp_cfg, monkeypatch):
    sent, calls = env
    monkeypatch.setattr(tmp_cfg, "wa_send", True)
    assert copilot.manual("Олег, добрый день! Высылаю план оплаты.", name="олег") == ""
    d = copilot.get(1)
    assert d["phone"] == "971500000010" and d["mode"] == "manual" and not calls       # без LLM
    data = [b.get("callback_data") for r in copilot.buttons(d) for b in r]
    assert "x:send:1" in data and "x:alt:1" not in data
    assert not (tmp_cfg.data_dir / "wa" / "outbox.jsonl").exists()                    # сам ничего не отправил
    assert "не нашла" in copilot.manual("привет", name="Никто")
    assert copilot.manual("", name="олег")
    get_store().update("971500000010", status="do_not_contact")
    assert "не пишем" in copilot.manual("привет", name="Олег")
    assert "не пишем" in copilot.manual("привет", phone="+971 50 000 0010")
