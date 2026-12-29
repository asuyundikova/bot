"""Задания для Muse: только на номер Аиды, один получатель, лимит в день, стоп-статусы."""
import json

from fu import db, muse
from fu.store import get_store


def test_muse_task(tmp_cfg, monkeypatch):
    monkeypatch.setattr(tmp_cfg, "wa_send", True)
    monkeypatch.setattr(tmp_cfg, "wa_phone2", "")
    assert "не знаю твой номер" in muse.task("agent", "Hi Anna", phone="971500000011")
    db.kv_set("daily_post_wa", "971500000099")
    get_store().upsert_many([{"key": "971500000012", "phone": "971500000012", "name": "Stop", "status": "do_not_contact"}])
    assert muse.task("agent", "Hi Anna, it's Aida", name="Anna", phone="+971 50 000 0011", agency="Alpha RE") == ""
    assert "уже отправлено" in muse.task("agent", "Hi again", phone="971500000011")
    assert "не пишем" in muse.task("client", "Hi", phone="971500000012")
    assert muse.task("group", "Good morning!", group="OBG - Alpha") == ""
    recs = [json.loads(x) for x in (tmp_cfg.data_dir / "wa" / "outbox.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {r["phone"] for r in recs} == {"971500000099"} and len(recs) == 2          # только на её номер
    assert recs[0]["text"].startswith("ЗАДАНИЕ\nКому: агент\nИмя: Anna\nНомер: +971500000011\nАгентство: Alpha RE")
    assert "Группа: OBG - Alpha" in recs[1]["text"]
    for i in range(20, 28):
        assert muse.task("agent", "Hi", phone=f"9715000000{i}") == ""
    assert "лимит" in muse.task("agent", "Hi", phone="971500000040")
