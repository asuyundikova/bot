"""Задания для Muse: сначала карточка Аиде, на её номер — только после кнопки; один получатель, лимит, стоп-статусы."""
import json

from fu import db, muse, tg
from fu.store import get_store


def test_muse_task_needs_button(tmp_cfg, monkeypatch):
    cards = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **k: cards.append((text, buttons)) or {"message_id": 1})
    monkeypatch.setattr(tmp_cfg, "wa_send", True)
    monkeypatch.setattr(tmp_cfg, "wa_phone2", "")
    outbox = tmp_cfg.data_dir / "wa" / "outbox.jsonl"
    assert "не знаю твой номер" in muse.task("agent", "Hi Anna", phone="971500000011")
    db.kv_set("daily_post_wa", "971500000099")
    get_store().upsert_many([{"key": "971500000012", "phone": "971500000012", "name": "Stop", "status": "do_not_contact"}])
    assert "не пишем" in muse.task("client", "Hi", phone="971500000012")
    assert muse.task("agent", "Hi Anna, it's Aida", name="Anna", phone="+971 50 000 0011", agency="Alpha RE") == ""
    assert cards[-1][1][0][0]["callback_data"] == "mu:send:1" and not outbox.exists()      # без кнопки — ничего
    assert muse.send("1") == ""
    assert "уже отправлено" in muse.send("1")
    assert muse.task("group", "Good morning!", group="OBG - Alpha") == "" and muse.send("2") == ""
    recs = [json.loads(x) for x in outbox.read_text(encoding="utf-8").splitlines()]
    assert {r["phone"] for r in recs} == {"971500000099"} and len(recs) == 2                # только на её номер
    assert recs[0]["text"].startswith("ЗАДАНИЕ\nКому: агент\nИмя: Anna\nНомер: +971500000011\nАгентство: Alpha RE")
    assert "Группа: OBG - Alpha" in recs[1]["text"]
    assert muse.task("agent", "Hi again", phone="971500000011") == ""
    assert "уже уходило" in muse.send("3")
    for i in range(20, 28):
        assert muse.task("agent", "Hi", phone=f"9715000000{i}") == "" and muse.send(str(i - 16)) == ""
    assert muse.task("agent", "Hi", phone="971500000040") == "" and "лимит" in muse.send("12")
