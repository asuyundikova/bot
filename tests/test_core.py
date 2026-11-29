import io
import json
import zipfile
from datetime import date

from fu import importer, news, phones, rules, whatsapp

IOS = """[12.10.2026, 14:03:12] Aida Realty: Добрый день, Марина! Отправила брошюру Sobha Hartland 2
‎[12.10.2026, 14:05:40] Марина: Спасибо, посмотрю. Интересует 1BR до 1.6M
[12.10.2026, 14:06:01] Марина: ‎image omitted
[13.10.2026, 09:00:00] Aida Realty: Скинула планировки
и прайс
"""
ANDROID_US = """10/14/26, 9:15 PM - Messages and calls are end-to-end encrypted.
10/14/26, 9:15 PM - Aida: Hi John, sending the sales offer for Emaar Beachfront
10/15/26, 10:02 AM - +971 50 123 4567: Thanks, will check with my client
"""


def test_ios_zip(tmp_path):
    z = tmp_path / "WhatsApp Chat - Марина.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("_chat.txt", IOS)
    [chat] = whatsapp.load_file(z)
    assert chat.title == "Марина"
    assert len(chat.messages) == 4
    assert chat.messages[2].text == "[вложение]"
    assert chat.messages[3].text == "Скинула планировки\nи прайс"
    assert chat.last_dt.strftime("%Y-%m-%d %H:%M") == "2026-10-13 09:00"
    assert chat.phone == ""


def test_android_us_ampm_and_phone(tmp_path):
    f = tmp_path / "WhatsApp Chat with +971 50 123 4567.txt"
    f.write_text(ANDROID_US, encoding="utf-8")
    [chat] = whatsapp.load_file(f)
    assert len(chat.messages) == 2  # системное сообщение пропущено
    assert chat.messages[0].dt.hour == 21
    assert chat.messages[1].dt.strftime("%Y-%m-%d %H") == "2026-10-15 10"
    assert chat.phone == "971501234567"
    assert chat.key == "971501234567"


def test_mark_mine_autodetect():
    a = whatsapp.parse_text(IOS, "Марина")
    b = whatsapp.parse_text("[01.11.2026, 10:00:00] Aida Realty: Привет\n[01.11.2026, 10:01:00] Олег: Да\n", "Олег")
    c = whatsapp.parse_text("[02.11.2026, 10:00:00] Aida Realty: Hi\n[02.11.2026, 10:01:00] Sam: ok\n", "Sam")
    assert whatsapp.mark_mine([a, b, c], []) == "Aida Realty"
    assert a.messages[0].mine and not a.messages[1].mine
    assert "Я (Аида):" in a.render()


def test_phones():
    assert phones.normalize("+971 50 123-45-67") == "971501234567"
    assert phones.normalize("050 123 4567") == "971501234567"
    assert phones.normalize("00971501234567") == "971501234567"
    assert phones.normalize("8 916 123 45 67") == "79161234567"
    assert phones.normalize("123") == ""
    link = phones.wa_link("971501234567", "Привет & как ты?")
    assert link.startswith("https://wa.me/971501234567?text=") and "%26" in link
    assert phones.wa_link("971501234567", "я" * 2000) == "https://wa.me/971501234567"


def _row(**kw):
    base = {"key": "1", "phone": "971500000001", "status": "active", "checked": "yes",
            "last_contact": "2026-10-01", "last_followup": "", "priority": "2", "no_reply_count": "0"}
    base.update(kw)
    return base


def test_rules():
    t = date(2026, 11, 29)
    assert rules.why_not(_row(), t) == ""
    assert "do_not_contact" in rules.why_not(_row(status="do_not_contact"), t)
    assert rules.why_not(_row(checked=""), t) == "не проверен"
    assert "меньше 7" in rules.why_not(_row(last_followup="2026-11-25"), t)
    assert "меньше 7" in rules.why_not(_row(last_contact="2026-11-27"), t)
    assert rules.why_not(_row(next_after="2026-12-15"), t).startswith("не раньше")
    assert rules.why_not(_row(no_reply_count="4"), t)
    assert rules.why_not(_row(phone=""), t) == "нет телефона"
    rows = [_row(key=str(i), priority=str(1 + i % 3)) for i in range(30)]
    picked = rules.pick(rows, today=t)
    assert len(picked) == 10 and all(r["priority"] == "1" for r in picked)


def test_leads_mapping():
    values = [["Created", "Full Name", "Phone", "Project", "Comment"],
              ["29/11/2026 10:00", "Ivan", "+971 55 000 1111", "Binghatti", "2BR, budget 2M"],
              ["29/11/2026 11:00", "No phone", "", "X", ""]]
    rows = importer.leads_rows(values)
    assert len(rows) == 1
    assert rows[0]["phone"] == "971550001111" and rows[0]["last_contact"] == "2026-11-29"
    assert "Binghatti" in rows[0]["interest"] and "2BR" in rows[0]["interest"]


HTML = """<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="dubaidev/101">
<div class="tgme_widget_message_text">Emaar запускает новый проект в <b>Dubai Hills</b>: 1BR от 1.4M AED</div>
<a class="tgme_widget_message_date"><time datetime="2026-11-28T09:00:00+00:00">09:00</time></a></div></div>
<div class="tgme_widget_message" data-post="dubaidev/102"><div class="tgme_widget_message_photo"></div>
<time datetime="2026-11-28T10:00:00+00:00"></time></div>"""


def test_news_parse_and_score():
    posts = news.parse_channel_html(HTML, "dubaidev")
    assert [p["id"] for p in posts] == ["dubaidev/101"]  # пост без текста пропущен
    assert "Dubai Hills" in posts[0]["text"] and posts[0]["date"] == "2026-11-28"
    tags = {"areas": ["Dubai Hills"], "types": ["1BR"], "developers": ["Emaar"],
            "budget_min_aed": 1_400_000, "budget_max_aed": 0, "kind": "launch"}
    hot = {"area": "Dubai Hills, JVC", "property_type": "1BR", "budget": "до 1.6M AED", "interest": "Emaar"}
    cold = {"area": "Palm Jumeirah", "property_type": "villa", "budget": "10M", "interest": ""}
    assert news.score_news(hot, tags) >= 14
    assert news.score_news(cold, tags) == 0
    assert news._budget_aed("до 1.5M AED") == 1_500_000
    assert news._budget_aed("$500k") > 1_800_000


def test_store_upsert_keeps_manual_edits(tmp_cfg):
    from fu.store import get_store
    s = get_store()
    s.upsert_many([{"key": "971", "phone": "971", "name": "Марина", "interest": "1BR", "last_contact": "2026-10-01"}])
    s.update("971", interest="1BR в Hills (правка Аиды)", checked="yes")
    s.upsert_many([{"key": "971", "phone": "971", "interest": "другое", "last_contact": "2026-11-01",
                    "last_topic": "ждёт планировки"}], overwrite=("last_topic",))
    r = s.get("971")
    assert r["interest"] == "1BR в Hills (правка Аиды)"
    assert r["last_contact"] == "2026-11-01" and r["last_topic"] == "ждёт планировки"
    assert r["checked"] == "yes" and r["status"] == "new"
