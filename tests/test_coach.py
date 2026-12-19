from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from fu import coach, db, llm, tg, tts

DXB = ZoneInfo("Asia/Dubai")
QS = [{"q": f"Вопрос {i}?", "answer": f"Ответ {i}"} for i in range(5)]


@pytest.fixture
def env(tmp_cfg, monkeypatch):
    sent, prompts = [], []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append(text) or {"message_id": len(sent)})
    monkeypatch.setattr(tg, "send_voice", lambda *a, **k: sent.append("VOICE"))
    monkeypatch.setattr(tg, "system", lambda *a, **k: None)
    monkeypatch.setattr(tg, "spawn", lambda fn, *a: fn(*a))
    monkeypatch.setattr(tts, "synth", lambda *a, **k: "x.ogg")

    def fake(prompt, schema, **kw):
        prompts.append(prompt)
        p = schema["properties"]
        if "lesson" in p:
            return {"digest": "Рынок спокоен.", "lesson": "Урок. " * 50, "questions": QS}
        if "feedback" in p:
            return {"score": 1 if "верно" in prompt.rsplit("): ", 1)[1] else 0, "feedback": "ок"}
        if "reply" in p:
            return {"reply": "А почему я должен верить Samana?", "done": False}
        if "sample" in p:
            return {"strong": "спокойный тон", "replace": "меньше цифр", "sample": "Понимаю ваш вопрос.", "score": 0.6}
        return {"meetings": 2, "agent_touches": 4, "followups": 0, "posts": 1, "moved": "звонок Анне"}
    monkeypatch.setattr(llm, "ask_json", fake)
    return sent, prompts


def test_week_and_schedule(env):
    sent, _ = env
    mon = datetime(2026, 12, 21, 7, 0, tzinfo=DXB)
    assert coach.tick(mon) is None  # не запущено
    coach.start(now=mon)
    assert coach.week(mon) == 1 and coach.week(mon + timedelta(days=8)) == 2 and coach.week(mon + timedelta(days=400)) == 12
    assert coach.tick(mon.replace(hour=9)) is None  # в день запуска урок не шлём
    tue = mon + timedelta(days=1)
    assert coach.tick(tue.replace(hour=8, minute=0)) is None
    assert coach.tick(tue.replace(hour=8, minute=20)) == "morning"
    assert "VOICE" in sent and any("Вопрос 1 из 5" in s for s in sent)
    assert coach.tick(tue.replace(hour=8, minute=40)) is None  # один раз в день
    assert coach.tick(tue.replace(hour=10, minute=1)) == "plan"
    assert coach.tick(tue.replace(hour=23)) is None  # опоздали больше чем на 3 часа — не навёрстываем
    sun = mon + timedelta(days=6)
    db.kv_set("coach_session", None)
    assert coach.tick(sun.replace(hour=8, minute=30)) is None and coach.tick(sun.replace(hour=19, minute=5)) == "weekly"


def test_quiz_flow_and_counters(env):
    sent, _ = env
    coach.start()
    coach.lesson()
    assert coach.on_text("это верно")
    assert coach.on_text("не знаю")
    coach.callback("skip")
    assert coach.on_text("верно") and coach.on_text("верно")
    assert coach.session() is None and any("Проверка: 3 из 5" in s for s in sent)
    today = coach._now().date()
    c = coach.counters(today, today)
    assert c["quiz_n"] == 5 and c["quiz_ok"] == 3
    assert not coach.on_text("обычная просьба к ассистенту")
    assert coach._weak()  # ошибки запомнены для повторения


def test_roleplay_and_debrief(env):
    sent, prompts = env
    coach.roleplay_start("Бот играет инвестора, который «думает»")
    assert coach.on_text("Понимаю, давайте посмотрим на сданные проекты")
    assert "Аида: Понимаю" in prompts[-1]
    coach.callback("debrief")
    assert any("Разбор тренировки" in s and "<code>Понимаю ваш вопрос.</code>" in s for s in sent)
    assert coach.session() is None
    today = coach._now().date()
    assert coach.counters(today, today)["roleplays"] == 1


def test_evening_and_stop(env):
    sent, _ = env
    coach.evening()
    assert coach.on_text("две встречи, четыре звонка, одно видео, Анне позвоню завтра")
    today = coach._now().date()
    c = coach.counters(today, today)
    assert c["meetings"] == 2 and c["agent_touches"] == 4 and c["posts"] == 1
    assert "звонок Анне" in sent[-1]
    coach.lesson()
    assert coach.on_text("стоп") and coach.session() is None


def test_notes_stay_local_and_marked(env, tmp_cfg, tmp_path):
    _, prompts = env
    f = tmp_path / "1700000000-intro.txt"
    f.write_text("План оплаты один процент в месяц. " * 20, encoding="utf-8")
    r = coach.add_notes(f)
    assert r["name"] == "intro" and (tmp_cfg.data_dir / "samana" / "intro.txt").exists()
    coach.lesson()
    assert "на слух" in prompts[0] and "План оплаты один процент" in prompts[0]
    with pytest.raises(ValueError):
        g = tmp_path / "empty.txt"
        g.write_text("мало", encoding="utf-8")
        coach.add_notes(g)
