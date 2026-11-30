"""Ассистент без команд: голос/текст, подтверждения действий, задачи по просьбе."""
import io
import json
import threading
import time

import pytest

from fu import approve_mcp, assistant, db, jobs, tg


@pytest.fixture
def sent(tmp_cfg, monkeypatch):
    out = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: out.append((text, buttons)) or {"message_id": 1})
    monkeypatch.setattr(tg, "edit", lambda *a, **kw: None)
    monkeypatch.setattr(tg, "api", lambda *a, **kw: None)
    return out


@pytest.fixture(autouse=True)
def no_llm_explain(monkeypatch):
    monkeypatch.setattr(approve_mcp, "explain", lambda tool, inp: {"what": "удалить временную папку", "changes": True})


def test_mcp_protocol_and_allow_deny(sent, monkeypatch):
    lines = []
    monkeypatch.setattr(approve_mcp.sys, "stdout", io.StringIO())
    approve_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    approve_mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    out = [json.loads(l) for l in approve_mcp.sys.stdout.getvalue().splitlines()]
    assert out[0]["result"]["serverInfo"]["name"] == "fu" and out[1]["result"]["tools"][0]["name"] == "approve"

    def press(choice):
        for _ in range(100):
            n = db.kv_get("approval_n", 0)
            if (db.kv_get(f"approval:{n}", {}) or {}).get("status") == "pending":
                approve_mcp.answer(n, choice)
                return
            time.sleep(0.02)
    threading.Thread(target=press, args=("no",)).start()
    assert approve_mcp.decide("Bash", {"command": "rm -rf /tmp/x"}, poll=0.02)["behavior"] == "deny"
    assert "rm -rf /tmp/x" in sent[-1][0] and sent[-1][1][0][0]["callback_data"].startswith("p:yes:")
    assert "Что хочу сделать" in sent[-1][0] and "удалить временную папку" in sent[-1][0]
    threading.Thread(target=press, args=("all",)).start()
    assert approve_mcp.decide("Bash", {"command": "systemctl restart x"}, poll=0.02)["behavior"] == "allow"
    n_before = db.kv_get("approval_n")
    assert approve_mcp.decide("Write", {"file_path": "/opt/x", "content": "y"})["behavior"] == "allow"  # 30 минут без вопросов
    assert db.kv_get("approval_n") == n_before


def test_timeout_denies(sent):
    assert approve_mcp.decide("Bash", {"command": "ls"}, wait=0.05, poll=0.01)["behavior"] == "deny"


def test_tools_allowlist(tmp_cfg, monkeypatch):
    monkeypatch.setattr(tmp_cfg, "crm_enabled", True)
    monkeypatch.setattr(tmp_cfg, "reelly_server", "mcp__reelly")
    allowed, disallowed = assistant._tools()
    assert "Bash" not in allowed and "Write" not in allowed  # только через подтверждение
    assert "mcp__reelly" in allowed and "mcp__westcore__get_lead" in allowed
    assert "mcp__westcore__send_email" in disallowed and "Read(./.env)" in disallowed
    cfg = json.loads(assistant.mcp_config())
    assert cfg["mcpServers"]["fu"]["args"] == ["-m", "fu.approve_mcp"]


def test_apply_actions(sent, monkeypatch):
    ran = []
    monkeypatch.setattr(jobs, "run", lambda names: ran.append(names) or ["✅ ok"])
    from fu import copilot
    monkeypatch.setattr(copilot, "run_and_post", lambda phone, mode="reply", extra="", lead=None: ran.append(phone))
    assistant.apply([{"type": "run_jobs", "jobs": ["all"]},
                     {"type": "analyze_client", "phone": "+971 50 000 0001", "client_name": "Ахмед"},
                     {"type": "crm_note", "lead_id": "L1", "text": "called, wants 2BR", "client_name": "Ахмед"}])
    assert ran == [["all"], "971500000001"]
    text, buttons = sent[-1]
    assert "called, wants 2BR" in text and buttons[0][0]["callback_data"] == "a:yes:1"
    from fu import crm
    calls = []
    monkeypatch.setattr(crm, "add_note", lambda lid, t: calls.append((lid, t)))
    assert assistant.confirm(1) == "📝 Заметка записана в CRM" and calls == [("L1", "called, wants 2BR")]
    assert assistant.confirm(1) == "Уже неактуально"  # второй раз не пишет


def test_jobs_run_isolated_errors(tmp_cfg, monkeypatch):
    monkeypatch.setattr(tmp_cfg, "crm_enabled", False)
    monkeypatch.setitem(jobs.JOBS, "news", ("Новости", lambda: (_ for _ in ()).throw(RuntimeError("сеть")), lambda: True))
    monkeypatch.setitem(jobs.JOBS, "queue", ("Очередь", lambda: "Очередь: 3", lambda: True))
    monkeypatch.setitem(jobs.JOBS, "report", ("Отчёт", lambda: "Отчёт ок", lambda: True))
    res = jobs.run(["all"])
    assert res[0].startswith("⏸") and "❌ Новости: сеть" in res and "✅ Очередь: 3" in res and "✅ Отчёт ок" in res


def test_free_text_and_voice_go_to_assistant(sent, tmp_cfg, monkeypatch):
    from fu import bot
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    got = []
    monkeypatch.setattr(assistant, "handle", lambda text: got.append(text))
    bot.handle({"update_id": 1, "message": {"from": {"id": 1}, "chat": {"id": 1}, "text": "собери новости"}})
    monkeypatch.setattr(tg, "download", lambda fid, dest: open(dest, "wb").write(b"ogg"))
    monkeypatch.setattr(assistant, "transcribe", lambda p: "что по Ахмеду")
    monkeypatch.setattr(bot.threading, "Thread", lambda target, daemon=True: type("T", (), {"start": lambda self: target()})())
    bot.handle({"update_id": 2, "message": {"from": {"id": 1}, "chat": {"id": 1},
                                            "voice": {"file_id": "f", "file_unique_id": "u1"}}})
    assert got == ["собери новости", "что по Ахмеду"]
    assert any("🎙" in t for t, _ in sent)
    bot.handle({"update_id": 3, "message": {"from": {"id": 999}, "chat": {"id": 999}, "text": "rm -rf /"}})
    assert len(got) == 2  # чужих не слушаем


def test_decode_telegram_voice(tmp_path):
    """Голосовое Telegram (OGG/Opus) декодируется в 16 кГц моно — без встроенного декодера faster-whisper."""
    av = pytest.importorskip("av")
    np = pytest.importorskip("numpy")
    p = tmp_path / "v.ogg"
    out = av.open(str(p), "w", format="ogg")
    st = out.add_stream("libopus", rate=48000)
    st.layout = "mono"
    sig = (0.3 * np.sin(2 * np.pi * 440 * np.arange(48000) / 48000)).astype(np.float32)
    fr = av.AudioFrame.from_ndarray(sig.reshape(1, -1), format="flt", layout="mono")
    fr.sample_rate = 48000
    for pk in st.encode(fr):
        out.mux(pk)
    for pk in st.encode(None):
        out.mux(pk)
    out.close()
    a = assistant.decode_audio(p)
    assert a.dtype == np.float32 and 15000 < len(a) < 17500 and 0.2 < abs(a).max() < 0.4


def test_card_plain_language_and_busy_notice(sent, tmp_cfg, monkeypatch):
    html = approve_mcp.describe("Bash", {"command": "journalctl -u followup-wa -n 25"},
                                {"what": "Посмотреть журнал WhatsApp-моста", "changes": False})
    assert "Посмотреть журнал" in html and "только просмотр" in html and "journalctl -u followup-wa" in html
    db.kv_set("approval_n", 5)
    db.kv_set("approval:5", {"status": "pending", "what": "Посмотреть журнал WhatsApp-моста"})
    from fu import bot
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    got = []
    monkeypatch.setattr(assistant, "handle", lambda text: got.append(text))
    bot.handle({"update_id": 1, "message": {"from": {"id": 1}, "chat": {"id": 1}, "text": "что за разрешение?"}})
    assert "жду твоего ответа" in sent[-1][0] and "Посмотреть журнал" in sent[-1][0]
    assert got == ["что за разрешение?"]  # сообщение не потерялось
