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


MY_GROUPS = [  # Excel Аиды: её группы
    {"group": "Thrive Agents OG", "agency": "Thrive State", "admin_name": "", "admin_phone": ""},
    {"group": "A&A Off-plan", "agency": "Allsopp & Allsopp", "admin_name": "", "admin_phone": ""},
    {"group": "Driven Leads", "agency": "Driven Properties", "admin_name": "", "admin_phone": ""},
]


def load(tmp_path, *kinds):
    """my_groups (Excel), directory (ссылка/справочник), contacts (.vcf) — в любом порядке."""
    out = None
    for k in kinds:
        f = tmp_path / {"my_groups": "groups.xlsx.txt", "directory": "dir.csv", "contacts": "c.vcf"}[k]
        f.write_text(VCF if k == "contacts" else "x", encoding="utf-8")
        out = regroup.import_source(str(f), k)
    return out


@pytest.fixture
def env(tmp_cfg, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append((text, buttons)) or {"message_id": len(sent)})
    monkeypatch.setattr(tg, "edit", lambda mid, text, buttons=None, **kw: sent.append(("EDIT " + text, buttons)))
    texts = iter(f"Hi! It's Aida, text {i}." for i in range(100))

    def fake(prompt, schema, **kw):
        if "groups" in schema["properties"]:
            return {"groups": MY_GROUPS}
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


def test_only_my_groups_directory_fills_contacts(env, tmp_cfg, tmp_path):
    chat(tmp_cfg, "971501110001", n_theirs=12, n_mine=10)   # Светлана — тёплая
    chat(tmp_cfg, "971501110003", n_theirs=0, n_mine=4)     # Kate — писала только Аида
    r = load(tmp_path, "directory", "contacts")
    assert r["agencies"] == 0 and r["my_groups"] == 0        # без Excel никому не пишем
    r = load(tmp_path, "my_groups")
    assert r["my_groups"] == 3 and r["agencies"] == 2 and r["via_warm"] == 1 and r["via_admin"] == 1
    assert r["no_contact"] == ["Driven Properties"]           # нет ни в справочнике, ни в контактах
    assert regroup.get("haus haus") is None                   # есть только в справочнике — не в работе
    thrive = regroup.get("thrive state")
    assert thrive["phone"] == "971501110001" and "обсуждали сделку" in thrive["reason"]
    assert regroup.get("allsopp allsopp")["phone"] == "971509990002"  # админ из справочника


def test_card_has_call_number_and_buttons(env, tmp_cfg, tmp_path):
    chat(tmp_cfg, "971501110001", 12, 10)
    load(tmp_path, "my_groups", "contacts", "directory")
    regroup.set_settings(active=True, old_phone="+971 52 000 0000")
    assert regroup.tick(datetime(2026, 12, 1, 9, 0, tzinfo=DXB)) is None
    key = regroup.tick(datetime(2026, 12, 1, 10, 0, tzinfo=DXB))
    assert key == "thrive state"  # тёплые — первыми
    text, buttons = env[-1]
    assert "📞 Позвонить: +971501110001" in text and "Привет, Светлана, как дела? Это Аида с OBG." in text
    flat = [b.get("callback_data") or b.get("url", "")[:17] for r in buttons for b in r]
    assert "https://wa.me/971" in flat and "g:next:thrive state" in flat and "g:done:thrive state" in flat


def test_text_template(env, tmp_cfg, tmp_path, monkeypatch):
    load(tmp_path, "my_groups", "directory")
    monkeypatch.setenv("FU_WA_PHONE", "971500000123")
    t = regroup.get("thrive state")
    en = regroup.write_text(t)
    assert en.startswith("Hi") and "how are you? This is Aida from OBG." in en
    assert "my new number +971 50 000 0123 to our group OBG - " + t["agency"] in en and "in advance" in en
    regroup.set_settings(lang="ru")
    ru = regroup.write_text(t)
    assert "как дела? Это Аида с OBG." in ru and "+971 50 000 0123 в нашу группу OBG - " + t["agency"] in ru
    assert regroup.first_name("Светлана agent Thrive State") == "Светлана" and regroup.first_name("") == ""


def test_next_person_and_reply(env, tmp_cfg, tmp_path, monkeypatch):
    chat(tmp_cfg, "971501110001", 12, 10)
    load(tmp_path, "my_groups", "contacts", "directory")
    regroup.set_settings(active=True)
    regroup.tick(datetime(2026, 12, 1, 12, 0, tzinfo=DXB))
    t = regroup.next_person("thrive state")
    assert t["phone"] == "971509990001" and "админу" in t["reason"]  # следующий — админ из справочника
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
    real = llm.ask_json
    monkeypatch.setattr(llm, "ask_json", lambda p, s, **k: {"tone": "conflict", "note": "ругались"}
                        if "tone" in s["properties"] else real(p, s, **k))
    load(tmp_path, "my_groups", "contacts", "directory")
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


def test_already_in_group_is_skipped(env, tmp_cfg, tmp_path):
    load(tmp_path, "my_groups", "directory")
    regroup.set_settings(active=True)
    regroup.tick(datetime(2026, 12, 1, 10, 0, tzinfo=DXB))           # карточка по первому агентству уже пришла
    first = [k for k in ("thrive state", "allsopp allsopp") if regroup.get(k)["status"] == "card"][0]
    n = regroup.set_joined_groups(["Thrive Agents OG 🏠", "A&A  Off-Plan", "Family"], "")
    assert n == 2
    assert regroup.get("thrive state")["status"] == "joined" and regroup.get("allsopp allsopp")["status"] == "joined"
    assert any("EDIT" in t and "писать не нужно" in t for t, _ in env)   # присланная карточка погасла
    assert regroup.tick(datetime(2026, 12, 1, 12, 0, tzinfo=DXB)) is None  # новых карточек по ним нет
    assert regroup.summary()["already_in"] == 2 and first
    # из одной группы её, оказывается, удалили (название просто висело в списке) — агентство возвращается в очередь
    regroup.set_joined_groups(["Thrive Agents OG 🏠", "Family"], "")
    assert regroup.get("thrive state")["status"] == "joined"
    back = regroup.get("allsopp allsopp")
    assert back["status"] == "todo" and back["phone"] and "уже в группе" not in (back["reason"] or "")
    assert regroup.tick(datetime(2026, 12, 1, 14, 0, tzinfo=DXB)) == "allsopp allsopp"


def test_group_matching_rules():
    m = regroup.match_joined
    assert m("thrive state", ["Thrive Agents OG"], ["thrive agents og"]) == "thrive agents og"
    assert m("driven", [], ["Driven Properties | Leads"]) == "Driven Properties | Leads"      # имя агентства в названии
    assert m("haus haus", ["H&H"], ["Work", "HH"]) == ""                                       # короткие — не совпадение
    assert m("thrive state", ["Thrive Agents OG"], ["Family", "Dubai brokers chat"]) == ""


def test_groups_event_from_bridge(env, tmp_cfg, tmp_path):
    load(tmp_path, "my_groups", "directory")
    now = datetime.now().timestamp()
    (tmp_cfg.data_dir / "wa").mkdir(exist_ok=True)
    (tmp_cfg.data_dir / "wa" / "events.jsonl").write_text(
        json.dumps({"t": "groups", "subjects": ["Thrive Agents OG"], "ts": now}) + "\n", encoding="utf-8")
    wa_live.ingest(now=now)
    assert regroup.get("thrive state")["status"] == "joined"
    assert regroup.joined_groups() == ["Thrive Agents OG"]


def test_no_cards_on_sunday(env, tmp_cfg, tmp_path):
    load(tmp_path, "my_groups", "contacts", "directory")
    regroup.set_settings(active=True)
    assert regroup.tick(datetime(2026, 12, 20, 10, 0, tzinfo=DXB)) is None  # воскресенье
    assert regroup.tick(datetime(2026, 12, 21, 10, 0, tzinfo=DXB))  # понедельник


def test_could_not_return_with_reason(env, tmp_cfg, tmp_path):
    load(tmp_path, "my_groups", "directory")
    regroup.set_settings(active=True)
    key = regroup.tick(datetime(2026, 12, 1, 10, 0, tzinfo=DXB))
    _, buttons = regroup.card(regroup.get(key))
    assert any(b.get("callback_data", "").startswith("g:fail:") for r in buttons for b in r)
    regroup.update(key, status="failing")
    text, buttons = regroup.card(regroup.get(key))
    labels = [b["text"] for r in buttons for b in r]
    assert "Почему не получилось?" in text and "Группы больше нет" in labels and "Компания закрылась" in labels
    regroup.fail(key, regroup.FAIL["f2"])
    text, buttons = regroup.card(regroup.get(key))
    assert "Не получилось вернуть: Компания закрылась" in text and regroup.stats()["failed"] == 1
    assert regroup.tick(datetime(2026, 12, 1, 12, 0, tzinfo=DXB)) != key  # повторно по нему не пишем
    regroup.update(key, status="sent", sent_at="2026-12-01 10:05")
    _, buttons = regroup.card(regroup.get(key))
    assert [b["text"] for r in buttons for b in r] == ["🚫 Не получилось вернуть"]  # и после отправки тоже


def test_switch_to_samana(env, tmp_cfg, tmp_path):
    load(tmp_path, "my_groups", "directory")
    regroup.set_settings(active=True, new_phone="971500000099")
    first = regroup.tick(datetime(2026, 12, 1, 10, 0, tzinfo=DXB))
    assert "Aida from OBG" in regroup.get(first)["text"] or "Аида с OBG" in regroup.get(first)["text"]
    other = [k for k in ("thrive state", "allsopp allsopp") if k != first][0]
    regroup.update(other, status="joined", reason="уже в группе")
    r = regroup.switch_to_samana()
    assert r == {"returned": 1, "rewritten": 1}
    text = regroup.get(first)["text"]
    assert "перешла из OBG в Samana" in text or "moved from OBG to Samana" in text
    assert "Samana - " in text and "группу OBG" not in text and "group OBG" not in text
    back = regroup.get(other)
    assert back["status"] == "todo" and back["reason"].startswith("тёплый")
    regroup.set_joined_groups(["Thrive Agents OG", "A&A Off-Plan"], "")   # группы OBG больше не снимают с очереди
    assert regroup.get(other)["status"] == "todo"
    assert regroup.tick(datetime(2026, 12, 1, 12, 0, tzinfo=DXB)) == other
    assert "группа Samana" in regroup.card(regroup.get(other))[0]


def test_export_groups(env, tmp_cfg, tmp_path):
    import openpyxl
    load(tmp_path, "my_groups", "directory")
    regroup.set_joined_groups(["Thrive Agents OG"], "")
    out, n = regroup.export_groups()
    ws = openpyxl.load_workbook(out).active
    rows = list(ws.iter_rows(values_only=True))
    assert n == len(rows) - 1 >= 2 and rows[0][1] == "Группа"
    assert {r[3] for r in rows[1:]} == {"да", "нет"}
    assert not any("971" in str(x) for r in rows for x in r)  # телефонов в списке нет


def test_export_groups_with_admins(env, tmp_cfg, tmp_path):
    import openpyxl
    load(tmp_path, "my_groups", "directory")
    out, n, k = regroup.export_groups(admins=True)
    rows = list(openpyxl.load_workbook(out).active.iter_rows(values_only=True))
    assert rows[0][6:8] == ("Админ 1 — имя", "Админ 1 — номер") and n == len(rows) - 1
    assert 1 <= k <= n and any(str(r[7] or "").startswith("+") for r in rows[1:])


def test_switch_back_to_obg(env, tmp_cfg, tmp_path):
    load(tmp_path, "my_groups", "directory")
    regroup.set_settings(active=True, new_phone="971500000099")
    regroup.switch_to_samana()
    first = regroup.tick(datetime(2026, 12, 1, 10, 0, tzinfo=DXB))
    second = regroup.tick(datetime(2026, 12, 1, 12, 0, tzinfo=DXB))
    assert "Samana" in regroup.get(first)["text"] and second and second != first
    regroup.db.kv_set("wa_groups", {"": ["Thrive Agents OG", "A&A Off-Plan"]}) if False else None
    regroup.set_joined_groups(["Thrive Agents OG"], "")          # в режиме Samana это никого не снимает
    assert regroup.get("thrive state")["status"] == "card"
    r = regroup.switch_to_obg()
    assert r["skipped"] == 1 and regroup.get("thrive state")["status"] == "joined"   # где она уже есть — не пишем
    other = regroup.get("allsopp allsopp")
    assert other["status"] == "card" and "OBG" in other["text"] and "Samana" not in other["text"]
