"""Пост дня: раз в день пн–сб, только заготовка Аиде, факты из базы."""
from datetime import datetime
from zoneinfo import ZoneInfo

from fu import daily_post, db, llm, tg


def test_daily_post_once_a_day_not_on_sunday(tmp_cfg, monkeypatch):
    sent, prompts = [], []
    monkeypatch.setattr(tg, "send", lambda text, *a, **k: sent.append(text) or {"message_id": 1})
    monkeypatch.setattr(tg, "spawn", lambda fn, *a: fn(*a))
    monkeypatch.setattr(llm, "ask_json", lambda prompt, schema, **k: prompts.append(prompt) or {
        "topic": "новый запуск", "post_en": "New launch <today>", "post_ru": "Новый запуск", "source": "[1]"})
    with db.conn() as c:
        c.execute("INSERT INTO news (id, channel, date, url, text, summary, relevant) VALUES "
                  "('a/1','a','2026-12-29','u','t','Запуск проекта в JVC',1)")
    tz = ZoneInfo(tmp_cfg.tz)
    assert not daily_post.tick(datetime(2026, 12, 29, 8, 0, tzinfo=tz))      # рано
    assert not daily_post.tick(datetime(2026, 12, 27, 9, 30, tzinfo=tz))     # воскресенье
    assert daily_post.tick(datetime(2026, 12, 29, 9, 5, tzinfo=tz))
    assert not daily_post.tick(datetime(2026, 12, 29, 9, 30, tzinfo=tz))     # второй раз за день — нет
    assert len(sent) == 1 and "Пост дня" in sent[0] and "New launch &lt;today&gt;" in sent[0]
    assert "Запуск проекта в JVC" in prompts[0] and "не обещай доходность" in prompts[0].lower()
    assert db.kv_get("daily_post_topics") == ["новый запуск"]


def test_daily_post_goes_to_own_number_only(tmp_cfg, monkeypatch):
    import json
    monkeypatch.setattr(tg, "send", lambda text, *a, **k: {"message_id": 1})
    monkeypatch.setattr(llm, "ask_json", lambda prompt, schema, **k: {
        "topic": "t", "post_en": "EN text", "post_ru": "RU текст", "source": "-"})
    monkeypatch.setattr(tmp_cfg, "wa_send", True)
    monkeypatch.setattr(tmp_cfg, "wa_phone2", "")
    outbox = tmp_cfg.data_dir / "wa" / "outbox.jsonl"
    daily_post.make()
    assert not outbox.exists()                      # номер не задан — в WhatsApp ничего
    db.kv_set("daily_post_wa", "971500000099")
    daily_post.make()
    recs = [json.loads(x) for x in outbox.read_text(encoding="utf-8").splitlines()]
    assert [r["text"] for r in recs] == ["EN text", "RU текст"] and {r["phone"] for r in recs} == {"971500000099"}
