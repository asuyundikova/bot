"""Два бота (клиенты -> Aida Leads, агенты -> основной), приём токена, запросы агентов с файлами. Данные вымышленные."""
import json
from datetime import datetime

import pytest

from fu import agent_req, bot, db, materials, tg, wa_live
from fu.store import get_store

FAKE_TOKEN = "1234567890:" + "A" * 35


@pytest.fixture
def env(tmp_cfg, monkeypatch):
    calls = []

    def fake_api(method, **params):
        calls.append((tg._token(), method, params))
        return {"message_id": len(calls)}
    monkeypatch.setattr(tg, "api", fake_api)
    monkeypatch.setattr(tmp_cfg, "tg_token", "MAIN")
    monkeypatch.setattr(tmp_cfg, "tg_leads_token", "LEADS")
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    return calls


def test_client_cards_go_to_leads_bot(env):
    from fu import queue
    with db.conn() as c:
        c.execute("INSERT INTO cards(batch,key,name,phone,text) VALUES('w','k','Олег','971500000001','Привет')")
    queue.post_card(queue.get_card(1))
    assert env[-1][0] == "LEADS" and env[-1][1] == "sendMessage"
    tg.send("ответ на команду")
    assert env[-1][0] == "MAIN"


def test_without_leads_token_everything_in_main(env, tmp_cfg, monkeypatch):
    monkeypatch.setattr(tmp_cfg, "tg_leads_token", "")
    with tg.leads():
        tg.send("x")
    assert env[-1][0] == "MAIN"


def test_spawn_keeps_bot(env):
    import threading
    done = threading.Event()

    def work():
        tg.send("из фона")
        done.set()
    with tg.leads():
        tg.spawn(work)
    done.wait(2)
    assert env[-1][0] == "LEADS"


def test_token_message_saved_deleted_not_sent_to_ai(env, tmp_cfg, monkeypatch, tmp_path):
    import requests

    from fu import assistant, config
    monkeypatch.setattr(tmp_cfg, "tg_leads_token", "")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    (tmp_path / ".env").write_text("FU_TG_TOKEN=MAIN\nFU_TG_LEADS_TOKEN=old\n", encoding="utf-8")

    class R:
        def json(self):
            return {"ok": True, "result": {"username": "AidaLeadsBot"}}
    monkeypatch.setattr(requests, "get", lambda url, timeout=0: R())
    monkeypatch.setattr(bot, "start_leads_bot", lambda: None)
    got = []
    monkeypatch.setattr(assistant, "handle", lambda t: got.append(t))
    bot.handle({"update_id": 1, "message": {"message_id": 77, "from": {"id": 1}, "chat": {"id": 1},
                                            "text": f"токен Aida Leads {FAKE_TOKEN}"}})
    assert got == []  # в ИИ не ушло
    assert ("MAIN", "deleteMessage", {"chat_id": 1, "message_id": 77}) in env
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert f"FU_TG_LEADS_TOKEN={FAKE_TOKEN}" in env_text and "old" not in env_text and "FU_TG_TOKEN=MAIN" in env_text
    assert any(tok == FAKE_TOKEN and m == "sendMessage" for tok, m, _ in env)  # приветствие в новом боте
    assert not any(FAKE_TOKEN in json.dumps(p, ensure_ascii=False) for _, _, p in env)  # токен нигде не повторён


def test_detect_and_reply_text():
    assert agent_req.detect("Hi, can you send brochure and floor plans for Maserati Island?") == {"brochure", "layout"}
    assert agent_req.detect("пришлите планировки и прайс") == {"layout", "price"}
    assert agent_req.detect("Good morning!") == set()
    t = agent_req.reply_text("en", "Omar", "Maserati Island", ["brochure", "layout"], ["price"], "")
    assert t.startswith("Hi Omar, here is the brochure and the floor plans for Maserati Island.")
    assert "I'll send the price list" in t
    assert "Which project" in agent_req.reply_text("en", "Omar", "", [], [], "")


def test_match_project_in_text(tmp_cfg):
    root = "/sites/M/Shared Documents/Projects"
    db.kv_set("materials_index", {"site": "s", "root": root, "folders": {
        root: [], root + "/Maserati Island by Samana Collecta": [], root + "/Samana Ocean Pearl 2": [],
        root + "/Maserati Island by Samana Collecta/Images": []}})
    assert materials.match_in_text("brochure for maserati island pls").endswith("Samana Collecta")
    assert materials.match_in_text("Ocean Pearl layouts?").endswith("Ocean Pearl 2")
    assert materials.match_in_text("send me the brochure") == ""


def test_agent_request_card_and_send(env, tmp_cfg, monkeypatch):
    monkeypatch.setattr(tmp_cfg, "wa_send", True)
    folder = "/sites/M/Shared Documents/Projects/Maserati Island by Samana Collecta"
    monkeypatch.setattr(materials, "match_in_text", lambda t: folder)
    mdir = tmp_cfg.data_dir / "materials"
    mdir.mkdir(parents=True)
    (mdir / "Brochure.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(materials, "fetch", lambda f, kinds: [
        {"path": str(mdir / "Brochure.pdf"), "name": "Brochure.pdf", "kind": "brochure"}] if "brochure" in kinds else [])
    monkeypatch.setattr(tg, "spawn", lambda fn, *a: fn(*a))
    now = datetime.now().timestamp()
    (tmp_cfg.data_dir / "wa").mkdir(exist_ok=True)
    (tmp_cfg.data_dir / "wa" / "events.jsonl").write_text(json.dumps(
        {"t": "msg", "kind": "live", "id": "A1", "jid": "971501110009@s.whatsapp.net", "phone": "971501110009",
         "fromMe": False, "ts": now, "name": "Omar Broker", "text": "Hi Aida, brochure and layout for Maserati Island please"}) + "\n",
        encoding="utf-8")
    wa_live.ingest(now=now)
    tok, method, params = env[-1]
    assert tok == "MAIN" and method == "sendMessage"  # карточка агента — в основном боте
    assert "Запрос агента" in params["text"] and "Brochure.pdf" in params["text"] and "не нашла: планировки" in params["text"]
    btn = params["reply_markup"]["inline_keyboard"]
    assert btn[0][0]["callback_data"] == "q:send:1"
    assert "971501110009" not in (db.kv_get("copilot_due", {}) or {})  # помощник по клиентам не запускается
    outbox = tmp_cfg.data_dir / "wa" / "outbox.jsonl"
    assert not outbox.exists()  # без «ок» ничего не уходит
    bot.handle({"update_id": 2, "callback_query": {"id": "q", "from": {"id": 1}, "data": "q:send:1",
                                                   "message": {"chat": {"id": 1}, "message_id": 1}}})
    rec = json.loads(outbox.read_text(encoding="utf-8"))
    assert rec["ref"] == "ar1" and rec["files"][0]["name"] == "Brochure.pdf" and rec["text"].startswith("Hi Omar")
    agent_req.on_sent("ar1", True)
    assert agent_req.get(1)["status"] == "sent"


def test_crm_client_asking_brochure_goes_to_copilot(env, tmp_cfg, monkeypatch):
    get_store().upsert_many([{"key": "971500000055", "phone": "971500000055", "name": "Hans", "role": "client",
                              "crm_id": "L9", "status": "active"}])
    assert agent_req.handle({"text": "send me the brochure", "name": "Hans"}, "971500000055",
                            get_store().get("971500000055")) is False


def test_sealed_secret_roundtrip(tmp_cfg, tmp_path):
    from fu import sealed
    key, env, box = tmp_path / "k.pem", tmp_path / ".env", tmp_path / "sealed.txt"
    env.write_text("FU_TG_TOKEN=MAIN\n", encoding="utf-8")
    pub = sealed.public_pem(key)
    assert "PRIVATE" not in pub and oct(key.stat().st_mode)[-3:] == "600"
    other = sealed.public_pem(tmp_path / "other.pem")
    box.write_text("\n".join([
        "# comment",
        "a1 " + sealed.seal(pub, f"FU_TG_LEADS_TOKEN={FAKE_TOKEN}"),
        "a2 " + sealed.seal(pub, "FU_WA_SEND=1"),                      # не из разрешённых
        "a3 " + sealed.seal(other, f"FU_TG_LEADS_TOKEN={FAKE_TOKEN}"),  # чужой ключ
        "a4 " + sealed.seal(pub, "FU_TG_LEADS_TOKEN=rm -rf /")]), encoding="utf-8")
    assert FAKE_TOKEN not in box.read_text(encoding="utf-8")
    assert sealed.unseal_all(box, key, env) == ["FU_TG_LEADS_TOKEN"]
    assert env.read_text(encoding="utf-8") == f"FU_TG_TOKEN=MAIN\nFU_TG_LEADS_TOKEN={FAKE_TOKEN}\n"
    assert sealed.unseal_all(box, key, env) == []  # повторно не применяется


def _agent_env(tmp_cfg, monkeypatch, fetch_kinds=("brochure",)):
    monkeypatch.setattr(tmp_cfg, "wa_send", True)
    folder = "/sites/M/Shared Documents/Projects/Maserati Island by Samana Collecta"
    monkeypatch.setattr(materials, "match_in_text", lambda t: folder if "maserati" in t.lower() else "")
    monkeypatch.setattr(materials, "link", lambda: "x")
    mdir = tmp_cfg.data_dir / "materials"
    mdir.mkdir(parents=True, exist_ok=True)
    (mdir / "B.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(materials, "fetch", lambda f, kinds: [
        {"path": str(mdir / "B.pdf"), "name": "B.pdf", "kind": k} for k in fetch_kinds if k in kinds])
    (tmp_cfg.data_dir / "wa").mkdir(exist_ok=True)
    return tmp_cfg.data_dir / "wa" / "outbox.jsonl"


def test_auto_reply_to_known_agent_simple_request(env, tmp_cfg, monkeypatch):
    outbox = _agent_env(tmp_cfg, monkeypatch)
    rid = agent_req.build("971501110010", "Omar", "Brochure for Maserati Island for my client please", is_agent=True)
    rec = json.loads(outbox.read_text(encoding="utf-8"))
    assert rec["ref"] == f"ar{rid}" and rec["files"][0]["name"] == "B.pdf"
    r = agent_req.get(rid)
    assert r["status"] == "queued" and "автоматически" in r["note"]


def test_no_auto_for_unknown_missing_or_offer(env, tmp_cfg, monkeypatch):
    outbox = _agent_env(tmp_cfg, monkeypatch)
    agent_req.build("971501110011", "X", "brochure for Maserati Island", is_agent=False)       # не понятно, агент ли
    agent_req.build("971501110012", "Y", "brochure and layout for Maserati Island", is_agent=True)  # layout не найден
    agent_req.build("971501110013", "Z", "send brochure", is_agent=True)                         # проект не назван
    rid = agent_req.build("971501110014", "W", "sales offer for Maserati Island, brochure too", is_agent=True)
    assert not outbox.exists()
    assert "which unit type and budget" in agent_req.get(rid)["reply"]
    assert agent_req.known_agent("971500000000", None, "it's for my client") is True
    assert agent_req.known_agent("971500000000", None, "send me the brochure") is False


def test_auto_daily_cap_and_switch(env, tmp_cfg, monkeypatch):
    outbox = _agent_env(tmp_cfg, monkeypatch)
    monkeypatch.setattr(tmp_cfg, "agent_auto_daily", 1)
    agent_req.build("971501110020", "A", "brochure Maserati Island", is_agent=True)
    agent_req.build("971501110021", "B", "brochure Maserati Island", is_agent=True)
    assert len(outbox.read_text(encoding="utf-8").splitlines()) == 1  # второй — карточкой на «ок»
    monkeypatch.setattr(tmp_cfg, "agent_auto", False)
    monkeypatch.setattr(tmp_cfg, "agent_auto_daily", 99)
    agent_req.build("971501110022", "C", "brochure Maserati Island", is_agent=True)
    assert len(outbox.read_text(encoding="utf-8").splitlines()) == 1
