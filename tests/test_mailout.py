"""Email-рассылка агентствам: импорт, шаблон, партии с подтверждением, отписка, приём ящика. Данные вымышленные."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from fu import db, mailout, tg

DXB = ZoneInfo("Asia/Dubai")


class FakeSMTP:
    sent = []
    fail_for = set()

    def __init__(self, *a, **k):
        pass

    def starttls(self):
        pass

    def login(self, u, p):
        if p == "wrong":
            raise RuntimeError("535 Authentication unsuccessful")

    def send_message(self, msg):
        if msg["To"] in self.fail_for:
            raise RuntimeError("550 mailbox unavailable")
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


@pytest.fixture
def env(tmp_cfg, monkeypatch, tmp_path):
    out = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: out.append((text, buttons)) or {"message_id": len(out)})
    monkeypatch.setattr(tg, "edit", lambda mid, text, buttons=None, **kw: out.append(("EDIT " + text, buttons)))
    monkeypatch.setattr(tg, "api", lambda *a, **k: None)
    monkeypatch.setattr(mailout.smtplib, "SMTP", FakeSMTP)
    FakeSMTP.sent, FakeSMTP.fail_for = [], set()
    monkeypatch.setattr(tmp_cfg, "mail_user", "aida@dev.example")
    monkeypatch.setattr(tmp_cfg, "mail_pass", "app-pass")
    monkeypatch.setattr(tmp_cfg, "tg_owner_id", 1)
    f = tmp_path / "top.csv"
    rows = ["№,Агентство,Почему в списке,Email офиса (с сайта),Контакт 1 email"]
    rows += [f"{i},Agency {i},Samana на сайте,info@agency{i}.example,broker{i}@gmail.com" for i in range(1, 9)]
    rows += ["9,No Mail Agency,,,"]
    f.write_text("\n".join(rows), encoding="utf-8")
    return out, f


def test_import_takes_office_email_not_broker(env):
    _, f = env
    r = mailout.import_file(f)
    assert r["found"] == 8 and r["added"] == 8 and r["todo"] == 8
    with db.conn() as c:
        emails = [x["email"] for x in c.execute("SELECT email FROM mail_targets ORDER BY pos")]
    assert emails[0] == "info@agency1.example" and not any("gmail" in e for e in emails)
    assert mailout.import_file(f)["added"] == 0  # повторный импорт не дублирует


def test_not_ready_until_placeholders_filled(env):
    _, f = env
    mailout.import_file(f)
    mailout.set_settings(active=True)
    assert mailout.ready() == "нет текста письма"
    left = mailout.set_template("Samana x {agency}", "Hi {agency} team,\n\nCommission: [комиссия]\n\nAida")
    assert left == ["[комиссия]"] and "не заполнено" in mailout.ready()
    assert mailout.tick(datetime(2026, 12, 21, 11, 0, tzinfo=DXB)) is None
    mailout.set_template("Samana x {agency}", "Hi {agency} team,\n\nCommission: 5%.\n\nAida")
    assert mailout.ready() == ""


def test_batch_needs_approval_then_sends_with_unsubscribe(env):
    out, f = env
    mailout.import_file(f)
    mailout.set_template("Samana x {agency}", "Hi {agency} team,\n\nHappy to work together.\n\nAida")
    mailout.set_settings(active=True, daily=3)
    mailout.unsubscribe("info@agency2.example")
    assert mailout.tick(datetime(2026, 12, 19, 11, 0, tzinfo=DXB)) is None       # суббота
    assert mailout.tick(datetime(2026, 12, 21, 9, 0, tzinfo=DXB)) is None        # рано
    n = mailout.tick(datetime(2026, 12, 21, 11, 0, tzinfo=DXB))
    assert n == 1 and mailout.tick(datetime(2026, 12, 21, 15, 0, tzinfo=DXB)) is None  # одна карточка в день
    text, btn = out[-1]
    assert "Партия 1: 5 писем" in text and btn[0][0]["callback_data"] == "ml:send:1"  # первая партия — 5
    assert FakeSMTP.sent == []                                                    # без «ок» ничего не ушло
    FakeSMTP.fail_for = {"info@agency4.example"}
    r = mailout.send_batch(1, sleep=lambda s: None)
    assert r == {"sent": 4, "failed": 1}
    tos = [m["To"] for m in FakeSMTP.sent]
    assert "info@agency2.example" not in tos and tos[0] == "info@agency1.example"
    m = FakeSMTP.sent[0]
    assert m["Subject"] == "Samana x Agency 1" and "Hi Agency 1 team" in m.get_content()
    assert "unsubscribe" in m.get_content() and m["List-Unsubscribe"] == "<mailto:aida@dev.example?subject=unsubscribe>"
    assert mailout.send_batch(1, sleep=lambda s: None) == {"sent": 0, "failed": 0}  # повторное нажатие не шлёт заново
    n2 = mailout.tick(datetime(2026, 12, 22, 11, 0, tzinfo=DXB))
    assert len(mailout.batch_rows(n2)) == 2                                        # остаток: 8 - 1 отписка - 5


def test_skip_returns_to_queue_and_pause(env):
    out, f = env
    mailout.import_file(f)
    mailout.set_template("S", "Hi {agency}")
    mailout.set_settings(active=True)
    n = mailout.tick(datetime(2026, 12, 21, 11, 0, tzinfo=DXB))
    from fu import bot
    bot.handle({"update_id": 1, "callback_query": {"id": "q", "from": {"id": 1}, "data": f"ml:pause:{n}",
                                                   "message": {"chat": {"id": 1}, "message_id": 1}}})
    assert mailout.stats() == {"todo": 8} and mailout.settings()["active"] is False
    assert mailout.tick(datetime(2026, 12, 22, 11, 0, tzinfo=DXB)) is None


def test_mailbox_message_handled_by_code_only(env, tmp_cfg, monkeypatch, tmp_path):
    out, _ = env
    from fu import assistant, bot, config
    monkeypatch.setattr(config, "ROOT", tmp_path)
    (tmp_path / ".env").write_text("FU_TG_TOKEN=MAIN\n", encoding="utf-8")
    got, api = [], []
    monkeypatch.setattr(assistant, "handle", lambda t: got.append(t))
    monkeypatch.setattr(tg, "api", lambda method, **kw: api.append((method, kw)))
    bot.handle({"update_id": 1, "message": {"message_id": 5, "from": {"id": 1}, "chat": {"id": 1},
                                            "text": "почта aida@samana.example S3cret-app-pass"}})
    assert got == [] and ("deleteMessage", {"chat_id": 1, "message_id": 5}) in api
    envtxt = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "FU_MAIL_USER=aida@samana.example" in envtxt and "FU_MAIL_PASS=S3cret-app-pass" in envtxt
    assert "подключён" in out[-1][0] and "S3cret" not in json.dumps(out, ensure_ascii=False)
    bot.handle({"update_id": 2, "message": {"message_id": 6, "from": {"id": 1}, "chat": {"id": 1},
                                            "text": "почта aida@samana.example wrong"}})
    assert got == []                                   # и короткий пароль в ИИ не уходит
    assert "войти не получилось" in out[-1][0] and "535" in out[-1][0]
