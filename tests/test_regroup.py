"""Возврат в группы агентств: разбор списка, 5 в день по слотам, разные тексты, подтверждение, ответ админа."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from fu import db, llm, regroup, tg, wa_live

DXB = ZoneInfo("Asia/Dubai")


@pytest.fixture
def env(tmp_cfg, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append((text, buttons)) or {"message_id": len(sent)})
    monkeypatch.setattr(tg, "edit", lambda mid, text, buttons=None, **kw: sent.append(("EDIT " + text, buttons)))
    texts = iter(f"Hi! It's Aida, text number {i}." for i in range(100))

    def fake(prompt, schema, **kw):
        if "admins" in schema["properties"]:
            return {"admins": [
                {"name": "Omar", "phone": "+971 50 111 2233", "group": "Dubai Agents OG", "agency": "Allsopp"},
                {"name": "Omar", "phone": "0501112233", "group": "Off-plan Leads", "agency": "Allsopp"},
                {"name": "Irina", "phone": "+7 916 000 0000", "group": "РУ брокеры Дубай", "agency": ""},
                {"name": "No phone", "phone": "", "group": "X", "agency": ""}]}
        assert "ОТЛИЧАТЬСЯ" in prompt
        return {"text": next(texts)}
    monkeypatch.setattr(llm, "ask_json", fake)
    return sent


def test_import_groups_by_admin(env, tmp_path):
    f = tmp_path / "admins.csv"
    f.write_text("name,phone,group\nOmar,+971501112233,Dubai Agents OG\n", encoding="utf-8")
    r = regroup.import_list(f)
    assert r == {"admins": 2, "added": 2, "groups": 3}  # Omar с двумя группами — одно сообщение
    omar = regroup.get("971501112233")
    assert json.loads(omar["groups"]) == ["Dubai Agents OG", "Off-plan Leads"]


def test_xlsx_is_read(env, tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.append(["Имя", "Телефон"])
    wb.active.append(["Omar", "+971501112233"])
    p = tmp_path / "a.xlsx"
    wb.save(p)
    assert "Omar" in regroup._file_text(p)


def test_slots_daily_limit_and_inactive(env, tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    regroup.import_list(f)
    assert regroup.tick(datetime(2026, 12, 1, 10, 5, tzinfo=DXB)) is None  # не запущено
    regroup.set_settings(active=True, old_phone="+971 55 000 0000", daily=1)
    assert regroup.tick(datetime(2026, 12, 1, 9, 30, tzinfo=DXB)) is None  # не слот
    first = regroup.tick(datetime(2026, 12, 1, 10, 5, tzinfo=DXB))
    assert first == "971501112233"
    assert regroup.tick(datetime(2026, 12, 1, 10, 40, tzinfo=DXB)) is None  # тот же слот
    assert regroup.tick(datetime(2026, 12, 1, 12, 0, tzinfo=DXB)) is None  # лимит дня = 1
    assert regroup.tick(datetime(2026, 12, 2, 10, 0, tzinfo=DXB)) == "79160000000"
    text, buttons = env[-1]
    assert "<code>Hi! It's Aida, text number 1.</code>" in text
    assert buttons[0][0]["url"].startswith("https://wa.me/79160000000?text=")


def test_send_confirm_and_reply(env, tmp_cfg, monkeypatch, tmp_path):
    monkeypatch.setattr(tmp_cfg, "wa_send", True)
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    monkeypatch.setattr(tg, "api", lambda *a, **k: None)
    f = tmp_path / "a.txt"
    f.write_text("x", encoding="utf-8")
    regroup.import_list(f)
    regroup.set_settings(active=True)
    regroup.tick(datetime(2026, 12, 1, 14, 0, tzinfo=DXB))
    from fu import bot
    cq = lambda d: {"update_id": 1, "callback_query": {"id": "q", "from": {"id": 1}, "data": d,
                                                       "message": {"chat": {"id": 1}, "message_id": 1}}}
    bot.handle(cq("g:send:971501112233"))
    outbox = tmp_cfg.data_dir / "wa" / "outbox.jsonl"
    assert not outbox.exists() and "Отправить этот текст" in env[-1][0]
    bot.handle(cq("g:yes:971501112233"))
    rec = json.loads(outbox.read_text(encoding="utf-8"))
    assert rec["ref"] == "cg971501112233" and rec["text"].startswith("Hi! It's Aida")
    regroup.on_sent("cg971501112233", True)
    assert regroup.get("971501112233")["status"] == "sent"
    # админ ответил через мост
    now = datetime.now().timestamp()
    (tmp_cfg.data_dir / "wa").mkdir(exist_ok=True)
    (tmp_cfg.data_dir / "wa" / "events.jsonl").write_text(json.dumps(
        {"t": "msg", "kind": "live", "id": "R1", "jid": "971501112233@s.whatsapp.net", "phone": "971501112233",
         "fromMe": False, "ts": now, "name": "Omar", "text": "Sure, added you back!"}) + "\n", encoding="utf-8")
    wa_live.ingest(now=now)
    assert regroup.get("971501112233")["status"] == "replied"
    assert any("added you back" in t for t, _ in env)
    assert "971501112233" not in (db.kv_get("copilot_due", {}) or {})  # помощник не вмешивается


def test_document_goes_to_assistant(env, tmp_cfg, monkeypatch):
    from fu import assistant, bot
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    monkeypatch.setattr(tg, "download", lambda fid, dest: open(dest, "w").write("x"))
    got = []
    monkeypatch.setattr(assistant, "handle", lambda text: got.append(text))
    bot.handle({"update_id": 1, "message": {"from": {"id": 1}, "chat": {"id": 1}, "caption": "админы групп",
                                            "document": {"file_id": "f", "file_name": "Agencies.xlsx", "file_size": 10}}})
    assert "Agencies.xlsx" in got[0] and "админы групп" in got[0]
