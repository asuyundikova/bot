"""WhatsApp-мост: история, авто-«Ответил»/«Отправила», незнакомые номера, LID, разбор истории. Данные вымышленные."""
import json
from datetime import datetime

import pytest

from fu import db, llm, queue, tg, wa_live
from fu.store import get_store

NOW = datetime(2026, 11, 29, 12, 0).timestamp()


def write(tmp_cfg, *events):
    p = tmp_cfg.data_dir / "wa"
    p.mkdir(parents=True, exist_ok=True)
    with (p / "events.jsonl").open("a", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def msg(i, phone, text, fromMe=False, ts=NOW - 60, kind="live", jid=None, name="Oleg"):
    return {"t": "msg", "kind": kind, "id": f"M{i}", "jid": jid or f"{phone}@s.whatsapp.net", "phone": phone,
            "fromMe": fromMe, "ts": ts, "name": "" if fromMe else name, "text": text}


@pytest.fixture
def sent(tmp_cfg, monkeypatch):
    out = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: out.append((text, buttons)) or {"message_id": len(out)})
    monkeypatch.setattr(tg, "edit", lambda *a, **kw: None)
    return out


def make_card(key, phone, text, status="pending"):
    with db.conn() as c:
        cid = c.execute("INSERT INTO cards(batch,key,name,phone,text,status) VALUES('w',?,?,?,?,?)",
                        (key, "Oleg", phone, text, status)).lastrowid
    return cid


def test_history_then_render_and_offset(tmp_cfg, sent):
    day = NOW - 30 * 86400
    write(tmp_cfg, msg(1, "971500000001", "Добрый день! Отправила брошюру Sobha", True, day, "history"),
          msg(2, "971500000001", "Спасибо, 2BR до 2.5M", False, day + 60, "history"),
          {"t": "history", "isLatest": True, "count": 2})
    r = wa_live.ingest(now=NOW)
    assert r["history"] == 2 and r["live"] == 0
    txt = (tmp_cfg.chats_dir / "971500000001.txt").read_text(encoding="utf-8")
    assert "Я (Аида): Добрый день" in txt and "Oleg: Спасибо" in txt
    assert not any("История" in t for t, _ in sent)  # служебное — в журнал, не в чат
    assert "WhatsApp history loaded" in (tmp_cfg.data_dir / "system.log").read_text(encoding="utf-8")
    assert wa_live.ingest(now=NOW)["new"] == 0  # повторно не читаем
    write(tmp_cfg, msg(1, "971500000001", "дубль", True, day, "history"))  # тот же id — не задваиваем
    wa_live.ingest(now=NOW)
    assert len(wa_live._load_chat("971500000001")) == 2


def test_reply_marks_card_and_notifies(tmp_cfg, sent):
    get_store().upsert_many([{"key": "971500000002", "phone": "971500000002", "name": "Oleg", "status": "active",
                              "checked": "yes", "no_reply_count": "2"}])
    cid = make_card("971500000002", "971500000002", "Олег, есть новость по Hartland", status="sent")
    write(tmp_cfg, msg(3, "971500000002", "Да, интересно, пришлите планировки"))
    r = wa_live.ingest(now=NOW)
    assert r["replied"] == 1
    assert queue.get_card(cid)["status"] == "replied"
    row = get_store().get("971500000002")
    assert row["no_reply_count"] == "0" and row["last_contact"] == datetime.now().date().isoformat()
    assert "ответил" in sent[-1][0] and "планировки" in sent[-1][0]


def test_own_message_marks_pending_sent(tmp_cfg, sent):
    get_store().upsert_many([{"key": "971500000003", "phone": "971500000003", "name": "Sara", "status": "active"}])
    text = "Sara, hi! Sobha opened a new tower in Hartland 2. Want the 2BR floorplans?"
    cid = make_card("971500000003", "971500000003", text)
    write(tmp_cfg, msg(4, "971500000003", text.replace("hi!", "hi,") + " 🙂", fromMe=True))
    assert wa_live.ingest(now=NOW)["sent"] == 1
    assert queue.get_card(cid)["status"] == "sent"
    assert get_store().get("971500000003")["last_followup"] == datetime.now().date().isoformat()


def test_unknown_number_once_a_day_and_add(tmp_cfg, sent):
    write(tmp_cfg, msg(5, "447900000099", "Hi, I'm a broker, client looking for 3BR in Marina", name="Broker Tom"),
          msg(6, "447900000099", "Are you there?", name="Broker Tom"))
    r = wa_live.ingest(now=NOW)
    assert r["unknown"] == 1
    text, buttons = sent[-1]
    assert "Broker Tom" in text and buttons[0][0]["callback_data"] == "w:add:447900000099"
    wa_live.add_unknown("447900000099")
    assert get_store().get("447900000099")["name"] == "Broker Tom"


def test_old_live_not_treated_as_now_and_groups_absent(tmp_cfg, sent):
    get_store().upsert_many([{"key": "971500000004", "phone": "971500000004", "status": "active"}])
    cid = make_card("971500000004", "971500000004", "x", status="sent")
    write(tmp_cfg, msg(7, "971500000004", "старое", ts=NOW - 5 * 3600, kind="append"))
    assert wa_live.ingest(now=NOW)["replied"] == 0
    assert queue.get_card(cid)["status"] == "sent"


def test_lid_resolved_via_mapping(tmp_cfg, sent):
    write(tmp_cfg, {"t": "lid", "lid": "12345@lid", "phone": "971500000005"},
          msg(8, "", "через lid", jid="12345@lid", kind="history", ts=NOW - 86400))
    wa_live.ingest(now=NOW)
    assert wa_live._load_chat("971500000005")[0]["text"] == "через lid"


def test_import_history(tmp_cfg, sent, monkeypatch):
    day = NOW - 10 * 86400
    write(tmp_cfg, *[msg(10 + i, "971500000006", f"сообщение {i}", fromMe=i % 2 == 0, ts=day + i, kind="history")
                     for i in range(4)],
          *[msg(20 + i, "971500000007", "спам", ts=day + i, kind="history") for i in range(5)])  # только входящие
    wa_live.ingest(now=NOW)

    def fake(prompt, schema, **kw):
        assert "Я (Аида): сообщение 0" in prompt
        return {"name": "Олег", "role": "client", "lang": "ru", "interest": "2BR", "area": "JVC",
                "property_type": "2BR", "budget": "1M", "sent": "", "last_topic": "думает", "outcome": "open",
                "priority": 2, "phone_in_chat": ""}
    monkeypatch.setattr(llm, "ask_json", fake)
    r = wa_live.import_history(days=365)
    assert r == {"chats": 1, "added": 1, "updated": 0, "errors": 0}
    assert get_store().get("971500000006")["name"] == "Олег"
    assert wa_live.import_history(days=365)["chats"] == 0  # без новых сообщений повторно не разбираем


def test_similar():
    assert wa_live.similar("Привет, Олег! Как дела?", "привет олег как дела") == 1.0
    assert wa_live.similar("совсем другое", "Sobha Hartland tower") < 0.6


def test_two_numbers_reply_goes_out_from_the_right_one(tmp_cfg, sent, monkeypatch):
    monkeypatch.setattr(tmp_cfg, "wa_phone2", "971500000222")
    d2 = tmp_cfg.data_dir / "wa2"
    d2.mkdir(parents=True)
    ev = msg(90, "971500000090", "Добрый день, пришлите SPA", kind="live")
    (d2 / "events.jsonl").write_text(json.dumps({**ev, "inst": "2"}, ensure_ascii=False) + "\n", encoding="utf-8")
    write(tmp_cfg, msg(91, "971500000091", "Hello", kind="live"))
    r = wa_live.ingest(now=NOW)
    assert r["new"] == 2
    assert wa_live.outbox_for("971500000090") == d2 / "outbox.jsonl"            # писал на второй номер
    assert wa_live.outbox_for("971500000091") == tmp_cfg.data_dir / "wa" / "outbox.jsonl"
    assert wa_live.outbox_for("971500000999") == tmp_cfg.data_dir / "wa" / "outbox.jsonl"  # незнакомый — основной
    assert len(wa_live._load_chat("971500000090")) == 1                         # переписки общие
    assert wa_live.ingest(now=NOW)["new"] == 0
