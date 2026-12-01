"""Возврат в группы: таблица + контакты телефона, тёплый знакомый по агентству, иначе админ. Данные вымышленные."""
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from fu import db, llm, regroup, tg, wa_live

DXB = ZoneInfo("Asia/Dubai")
VCF = """BEGIN:VCARD
VERSION:3.0
FN:Светлана agent Thrive State real estate
TEL;type=CELL:+971 50 111 0001
END:VCARD
BEGIN:VCARD
VERSION:3.0
FN:Omar Agent Allsopp & Allsopp Real Estate
item1.TEL:+971 50 111 0002
END:VCARD
BEGIN:VCARD
VERSION:3.0
FN:Мама
TEL:+7 916 000 0000
END:VCARD
BEGIN:VCARD
VERSION:3.0
FN:Kate agent Thrive State
TEL:+971 50 111 0003
END:VCARD
"""
SHEET = [
    {"name": "Admin Thrive", "phone": "+971 50 999 0001", "agency": "Thrive State Real Estate LLC", "role": "admin",
     "group": "Thrive Agents OG"},
    {"name": "Admin Allsopp", "phone": "+971 50 999 0002", "agency": "Allsopp & Allsopp", "role": "admin",
     "group": "A&A Off-plan"},
    {"name": "Admin Nobody", "phone": "+971 50 999 0003", "agency": "Haus & Haus", "role": "admin", "group": "H&H"},
]


@pytest.fixture
def env(tmp_cfg, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append((text, buttons)) or {"message_id": len(sent)})
    monkeypatch.setattr(tg, "edit", lambda mid, text, buttons=None, **kw: sent.append(("EDIT " + text, buttons)))
    texts = iter(f"Hi! It's Aida, text {i}." for i in range(100))

    def fake(prompt, schema, **kw):
        if "people" in schema["properties"]:
            return {"people": SHEET}
        if "tone" in schema["properties"]:
            return {"tone": "warm", "note": "обсуждали сделку в Arjan"}
        assert "ОТЛИЧАТЬСЯ" in prompt
        return {"text": next(texts)}
    monkeypatch.setattr(llm, "ask_json", fake)
    return sent


def chat(tmp_cfg, phone, n_theirs, n_mine, days_ago=10):
    d = tmp_cfg.data_dir / "wa" / "chats"
    d.mkdir(parents=True, exist_ok=True)
    ts = (datetime.now() - timedelta(days=days_ago)).timestamp()
    with (d / f"{phone}.jsonl").open("w", encoding="utf-8") as f:
        for i in range(n_theirs + n_mine):
            f.write(json.dumps({"id": f"{phone}-{i}", "ts": ts + i, "fromMe": i >= n_theirs, "text": "msg",
                                "name": "x", "phone": phone, "jid": ""}) + "\n")


def test_contact_names_and_vcf():
    assert regroup.parse_contact_name("Светлана agent Thrive State real estate") == ("Светлана", "Thrive State")
    assert regroup.parse_contact_name("Мама") == ("", "")
    people = regroup.parse_vcf(VCF)
    assert [(p["name"], p["agency"]) for p in people] == [
        ("Светлана", "Thrive State"), ("Omar", "Allsopp & Allsopp"), ("Kate", "Thrive State")]


def test_agency_matching():
    assert regroup.agency_key("Thrive State Real Estate LLC") == regroup.agency_key("Thrive State") == "thrive state"
    assert regroup.match_agency("Allsopp & Allsopp Real Estate", ["allsopp allsopp"]) == "allsopp allsopp"


def test_warm_agent_first_then_admin(env, tmp_cfg, tmp_path):
    chat(tmp_cfg, "971501110001", n_theirs=12, n_mine=10)   # Светлана — тёплая
    chat(tmp_cfg, "971501110003", n_theirs=0, n_mine=4)     # Kate — писала только Аида
    sheet = tmp_path / "sheet.csv"
    sheet.write_text("agency,admin,phone\n...", encoding="utf-8")
    regroup.import_source(str(sheet))
    vcf = tmp_path / "contacts.vcf"
    vcf.write_text(VCF, encoding="utf-8")
    r = regroup.import_source(str(vcf))
    assert r["agencies"] == 3 and r["via_warm"] == 1 and r["via_admin"] == 2
    thrive = regroup.get("thrive state")
    assert thrive["phone"] == "971501110001" and "тёплый контакт" in thrive["reason"]
    assert "обсуждали сделку" in thrive["reason"]
    assert regroup.get("allsopp allsopp")["phone"] == "971509990002"  # Omar без переписки -> админ
    assert regroup.get("haus haus")["phone"] == "971509990003"


def test_card_has_call_number_and_buttons(env, tmp_cfg, tmp_path):
    chat(tmp_cfg, "971501110001", 12, 10)
    vcf = tmp_path / "c.vcf"
    vcf.write_text(VCF, encoding="utf-8")
    regroup.import_source(str(vcf))
    regroup.set_settings(active=True, old_phone="+971 52 000 0000")
    assert regroup.tick(datetime(2026, 12, 1, 9, 0, tzinfo=DXB)) is None
    key = regroup.tick(datetime(2026, 12, 1, 10, 0, tzinfo=DXB))
    assert key == "thrive state"  # тёплые — первыми
    text, buttons = env[-1]
    assert "📞 Позвонить: +971501110001" in text and "<code>Hi! It's Aida" in text
    flat = [b.get("callback_data") or b.get("url", "")[:17] for r in buttons for b in r]
    assert "https://wa.me/971" in flat and "g:next:thrive state" in flat and "g:done:thrive state" in flat


def test_next_person_and_reply(env, tmp_cfg, tmp_path, monkeypatch):
    chat(tmp_cfg, "971501110001", 12, 10)
    vcf = tmp_path / "c.vcf"
    vcf.write_text(VCF, encoding="utf-8")
    regroup.import_source(str(vcf))
    sheet = tmp_path / "s.txt"
    sheet.write_text("x", encoding="utf-8")
    regroup.import_source(str(sheet))
    regroup.set_settings(active=True)
    regroup.tick(datetime(2026, 12, 1, 12, 0, tzinfo=DXB))
    t = regroup.next_person("thrive state")
    assert t["phone"] == "971509990001" and "админу" in t["reason"]  # следующий — админ
    monkeypatch.setattr(tmp_cfg, "wa_send", True)
    regroup.queue_send("thrive state")
    rec = json.loads((tmp_cfg.data_dir / "wa" / "outbox.jsonl").read_text(encoding="utf-8"))
    assert rec["phone"] == "971509990001"
    regroup.on_sent(rec["ref"], True)
    assert regroup.get("thrive state")["status"] == "sent"
    now = datetime.now().timestamp()
    (tmp_cfg.data_dir / "wa" / "events.jsonl").write_text(json.dumps(
        {"t": "msg", "kind": "live", "id": "R1", "jid": "971509990001@s.whatsapp.net", "phone": "971509990001",
         "fromMe": False, "ts": now, "name": "Admin", "text": "Added you back!"}) + "\n", encoding="utf-8")
    wa_live.ingest(now=now)
    assert regroup.get("thrive state")["status"] == "replied"
    assert any("Added you back" in t for t, _ in env)


def test_conflict_contact_never_chosen(env, tmp_cfg, monkeypatch, tmp_path):
    chat(tmp_cfg, "971501110001", 12, 10)
    monkeypatch.setattr(llm, "ask_json", lambda p, s, **k: {"tone": "conflict", "note": "ругались"}
                        if "tone" in s["properties"] else {"people": SHEET})
    vcf = tmp_path / "c.vcf"
    vcf.write_text(VCF, encoding="utf-8")
    regroup.import_source(str(vcf))
    assert regroup.get("thrive state")["phone"] != "971501110001"


def test_gsheet_all_tabs(monkeypatch):
    import requests

    class R:
        def __init__(self, text, ct="text/html"):
            self.text, self.content, self.ok, self.headers = text, text.encode(), True, {"content-type": ct}
    calls = []

    def get(url, timeout=0):
        calls.append(url)
        if "htmlview" in url:
            return R('<a href="#gid=0">A</a><a href="#gid=1234567">B</a>')
        return R("agency,phone\nX,1", "text/csv; charset=utf-8")
    monkeypatch.setattr(requests, "get", get)
    out = regroup.gsheet_csvs("https://docs.google.com/spreadsheets/u/0/d/1FAKEsheetIdForTests0000000000000000000000/htmlview#gid=1234567")
    assert len(out) == 2 and any("gid=0" in c for c in calls) and any("gid=1234567" in c for c in calls)


def test_document_goes_to_assistant(env, tmp_cfg, monkeypatch):
    from fu import assistant, bot
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    monkeypatch.setattr(tg, "download", lambda fid, dest: open(dest, "w").write("x"))
    got = []
    monkeypatch.setattr(assistant, "handle", lambda text: got.append(text))
    bot.handle({"update_id": 1, "message": {"from": {"id": 1}, "chat": {"id": 1}, "caption": "мои контакты",
                                            "document": {"file_id": "f", "file_name": "Contacts.vcf", "file_size": 10}}})
    assert "Contacts.vcf" in got[0] and "мои контакты" in got[0]
