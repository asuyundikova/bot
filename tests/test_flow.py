"""Полный цикл без сети: импорт чата -> проверка -> очередь -> отметки. LLM и Telegram подменены."""
import json
from datetime import date

from fu import importer, llm, queue, tg
from fu.store import get_store

CHAT = """[01.10.2026, 10:00:00] Aida: Добрый день, Олег! Отправила sales offer по Sobha One
[01.10.2026, 10:05:00] Олег: Спасибо. Смотрю 2BR в Sobha Hartland, бюджет 2.5M
[02.10.2026, 11:00:00] Aida: Есть ещё вариант в Creek, скину?
[02.10.2026, 11:30:00] Олег: Позже, я сейчас в отъезде
"""


def fake_llm(prompt, schema, **kw):
    props = schema["properties"]
    if "outcome" in props:
        return {"name": "Олег", "role": "client", "lang": "ru", "interest": "2BR Sobha Hartland",
                "area": "Sobha Hartland", "property_type": "2BR", "budget": "2.5M AED",
                "sent": "sales offer Sobha One", "last_topic": "в отъезде, просил позже",
                "outcome": "open", "priority": 1, "phone_in_chat": "+971 50 999 8877"}
    if "text" in props:
        assert "Олег" in prompt and "Sobha" in prompt
        return {"text": "Олег, добрый день! Вы вернулись из поездки? По Sobha Hartland вышла новость.",
                "news_id": "nonexistent", "reason": "его район"}
    raise AssertionError(props)


def test_full_cycle(tmp_cfg, monkeypatch):
    sent = []
    monkeypatch.setattr(llm, "ask_json", fake_llm)
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append((text, buttons)) or {"message_id": len(sent)})
    monkeypatch.setattr(tg, "edit", lambda *a, **kw: None)
    monkeypatch.setattr(tmp_cfg, "my_names", ["Aida"])

    (tmp_cfg.inbox_dir / "WhatsApp Chat - Олег.zip").write_bytes(b"")
    import zipfile
    with zipfile.ZipFile(tmp_cfg.inbox_dir / "WhatsApp Chat - Олег.zip", "w") as zf:
        zf.writestr("_chat.txt", CHAT)
    res = importer.import_inbox(workers=1)
    assert res["chats"] == 1 and res["added"] == 1 and res["errors"] == 0
    assert not list(tmp_cfg.inbox_dir.glob("*.zip"))  # файл ушёл в done/
    store = get_store()
    row = store.get("971509998877")
    assert row and row["chat_file"] == "олег.txt" and row["last_contact"] == "2026-10-02"
    assert (tmp_cfg.chats_dir / "олег.txt").exists()

    # до проверки Аидой в очередь не попадает
    assert queue.build(send=False)["cards"] == 0
    store.update("971509998877", checked="yes", status="active")
    out = queue.build()
    assert out["cards"] == 1
    card_text, buttons = sent[0]  # служебного заголовка в чате больше нет
    assert "Олег" in card_text and buttons[0][0]["url"].startswith("https://wa.me/971509998877?text=")
    card = queue.get_card(1)
    assert card["news_id"] == ""  # выдуманный id новости отброшен

    queue.mark(card, "sent")
    r = store.get("971509998877")
    assert r["last_followup"] == date.today().isoformat() and r["no_reply_count"] == "1"
    # повторно на этой неделе — нельзя
    assert queue.build(send=False)["cards"] == 0
    queue.mark(card, "stop")
    assert store.get("971509998877")["status"] == "do_not_contact"
    log = (tmp_cfg.data_dir / "log.csv").read_text(encoding="utf-8")
    assert "follow-up отправлен" in log and "просил не писать" in log
