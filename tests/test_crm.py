"""CRM: разбор stream-json, запреты инструментов, план Б+В, защита «не писать», новые лиды. Данные вымышленные."""
import json
import subprocess

import pytest

from fu import crm, db, tg
from fu.store import get_store


def stream(tool, result, tool_id="tu_1", is_error=False):
    ev = [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": tool_id, "name": tool, "input": {}}]}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tool_id, "is_error": is_error,
                                                   "content": [{"type": "text", "text": json.dumps(result)}]}]}},
        {"type": "result", "subtype": "success", "permission_denials": []},
    ]
    return "\n".join(json.dumps(e) for e in ev)


def lead(i, status, inquired="2026-11-20T10:00:00.000Z", note=None, phone=None):
    return {"lead_id": f"L{i}", "name": f"Client {i}", "phone": phone or f"+4479000000{i:02d}",
            "developer_site": "OHANA", "project": "ohanaaljurf", "status": status, "inquired_at": inquired,
            "last_note": {"at": "2026-11-21T08:00:00.000Z", "kind": "note", "text": note} if note else None}


class FakeCRM:
    """Подменяет subprocess.run: отвечает как Claude Code с MCP-инструментом CRM."""

    def __init__(self, leads):
        self.leads, self.calls = leads, []

    def __call__(self, cmd, input, **kw):
        tool = cmd[cmd.index("--allowedTools") + 1]
        args = json.loads(input.split("(JSON): ", 1)[1].split("\n", 1)[0])
        self.calls.append((tool, args, cmd))
        short = tool.split("__")[-1]
        if short == "list_my_leads":
            ls = [l for l in self.leads if not args.get("status") or l["status"] in args["status"]]
            ls.sort(key=lambda l: l["inquired_at"], reverse=True)
            off, lim = args.get("offset", 0), args.get("limit", 20)
            res = {"total": len(ls), "returned": len(ls[off:off + lim]), "leads": ls[off:off + lim]}
        elif short == "get_lead":
            l = next(x for x in self.leads if x["lead_id"] == args["lead_id"])
            res = {**l, "inquiry_message": "Need 5 bed villa", "country_code": "+44",
                   "timeline": [{"at": "2026-11-21T08:00:00.000Z", "kind": "note", "text": "budget 10-20M"}]}
        elif short == "add_note":
            res = {"ok": True}
        elif short == "set_status":
            res = {"previous_status": "New Lead"}
        else:
            res = {"follow_ups": []}
        return subprocess.CompletedProcess(cmd, 0, stdout=stream(tool, res), stderr="")


@pytest.fixture
def fake(tmp_cfg, monkeypatch):
    monkeypatch.setattr(tmp_cfg, "crm_enabled", True)
    from fu import config
    from datetime import datetime as real, timezone
    leads = [lead(1, "Good Lead", note="5-6 beds, 10-20M AED"), lead(2, "No Answer"),
             lead(3, "New Lead", inquired="2026-11-25T10:00:00.000Z"),
             lead(4, "New Lead", inquired="2026-06-01T10:00:00.000Z"),  # старый — не берём (план В: 60 дней)
             lead(5, "Wrong Number"), lead(6, "Not Interested")]
    f = FakeCRM(leads)
    monkeypatch.setattr(crm.subprocess, "run", f)

    class FakeDT(real):
        @classmethod
        def now(cls, tz=None):
            return real(2026, 11, 29, 8, 0, tzinfo=tz or timezone.utc)
    monkeypatch.setattr(crm, "datetime", FakeDT)
    return f


def test_extract_and_permissions(fake):
    res = crm.call("my_pipeline")
    assert res == {"follow_ups": []}
    tool, _, cmd = fake.calls[-1]
    assert tool == "mcp__westcore__my_pipeline"
    disallowed = cmd[cmd.index("--disallowedTools") + 1:]
    assert "mcp__westcore__send_email" in disallowed and "mcp__westcore__delete_lead" in disallowed
    assert "mcp__westcore__my_pipeline" not in disallowed
    with pytest.raises(crm.CRMError):
        crm.call("delete_lead", {})
    with pytest.raises(crm.CRMError):
        crm.call("reassign_lead", {})


def test_error_result_raises():
    s = stream("mcp__westcore__get_lead", {"error": "no"}, is_error=True)
    with pytest.raises(crm.CRMError):
        crm._extract_tool_result(s, "mcp__westcore__get_lead")
    with pytest.raises(crm.CRMError, match="не подключён"):
        crm._extract_tool_result('{"type":"result"}', "mcp__westcore__get_lead")


def test_sync_plan_b_plus_v(fake):
    r = crm.sync()
    assert r["live"] == 2 and r["new_fresh"] == 1
    rows = {x["crm_id"]: x for x in get_store().all()}
    assert set(rows) == {"L1", "L2", "L3"}  # Wrong Number/Not Interested без контакта у нас — не тащим, старый New Lead — нет
    assert rows["L1"]["priority"] == "1" and rows["L1"]["checked"] == "yes"
    assert rows["L1"]["last_topic"] == "5-6 beds, 10-20M AED" and rows["L1"]["last_contact"] == "2026-11-21"
    assert rows["L2"]["priority"] == "2" and rows["L3"]["priority"] == "3"
    from fu import rules
    from datetime import date
    order = [r["crm_id"] for r in rules.pick(get_store().all(), today=date(2026, 12, 5))]
    assert order == ["L1", "L2", "L3"]  # сначала живые, потом новые


def test_local_stop_survives_crm(fake):
    crm.sync()
    store = get_store()
    k = next(r["key"] for r in store.all() if r["crm_id"] == "L1")
    store.update(k, status="do_not_contact")
    crm.sync()
    assert store.get(k)["status"] == "do_not_contact"
    # а «Not Interested» в CRM закрывает и у нас
    fake.leads[1]["status"] = "Not Interested"
    crm.sync()
    k2 = next(r["key"] for r in store.all() if r["crm_id"] == "L2")
    assert store.get(k2)["status"] == "do_not_contact"


def test_merge_with_whatsapp_contact_by_phone(fake):
    get_store().upsert_many([{"key": "447900000001", "phone": "447900000001", "name": "Клиент из WA",
                              "chat_file": "wa.txt", "status": "active", "checked": "yes"}])
    crm.sync()
    rows = [r for r in get_store().all() if r["phone"] == "447900000001"]
    assert len(rows) == 1 and rows[0]["crm_id"] == "L1" and rows[0]["chat_file"] == "wa.txt"


def test_watch_first_run_silent_then_alerts(fake, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append((text, buttons)) or {"message_id": 1})
    from fu import crm_jobs
    assert crm_jobs.watch() == 0 and not sent  # первый запуск — только запоминаем
    fake.leads.append(lead(7, "New Lead", inquired="2026-11-29T07:00:00.000Z", phone="+971501112233"))
    assert crm_jobs.watch() == 1
    text, buttons = sent[0]
    assert "Client 7" in text and "Need 5 bed villa" in text
    assert buttons[0][0]["url"] == "https://wa.me/971501112233"
    assert any(b["callback_data"] == "s:gl:L7" for row in buttons for b in row if "callback_data" in b)
    assert crm_jobs.watch() == 0


def test_writes_use_exact_args(fake):
    crm.add_note("L1", "WhatsApp follow-up sent")
    crm.set_status("L1", "Responding")
    assert fake.calls[-2][1] == {"lead_id": "L1", "note": "WhatsApp follow-up sent"}
    assert fake.calls[-1][1] == {"lead_id": "L1", "status": "Responding"}
    with pytest.raises(crm.CRMError):
        crm.set_status("L1", "Lead Pool")


def test_queue_uses_crm_history(fake, monkeypatch):
    from fu import llm, queue
    crm.sync()
    seen = {}

    def fake_llm(prompt, schema, **kw):
        seen["p"] = prompt
        return {"text": "Hi!", "news_id": "", "reason": "r"}
    monkeypatch.setattr(llm, "ask_json", fake_llm)
    row = next(r for r in get_store().all() if r["crm_id"] == "L1")
    queue.write_message(row, [])
    assert "budget 10-20M" in seen["p"] and "Need 5 bed villa" in seen["p"]
    card = {"id": 1, "crm_id": "L1", "status": "sent", "phone": "1", "text": "x"}
    flat = [b.get("callback_data") for r in queue.card_buttons(card) for b in r]
    assert "n:L1" in flat and "s:rs:L1" in flat


def test_phone_explicit_code_not_localized():
    from fu import phones
    assert phones.normalize("+5012345678") == "5012345678"  # явный код — не превращаем в ОАЭ
    assert phones.normalize("0501234567") == "971501234567"
