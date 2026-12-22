import csv

import pytest

from fu import agencies, regroup, tg

HEAD = ("Агентство,Группа с агентством (есть / нет),Шанс создать группу по Samana,Почему,Приоритет,Брокеров,"
        "Представитель 1,Телефон 1,Email 1,Представитель 2,Телефон 2,Email 2,Представитель 3,Телефон 3,Email 3,"
        "Телефон офиса,Email офиса,WhatsApp офиса,Недорогие застройщики на сайте,Номер офиса DLD (ORN)").split(",")
ROWS = [
    ["EXAMPLE HOMES REAL ESTATE L.L.C", "", "высокий", "сильные в off-plan", "1 — топ-50", "42", "JOHN SAMPLE DOE",
     "+971500000001", "john@example-homes.test", "JANE ROE", "+97140000002", "", "", "", "", "+97140000002",
     "info@example-homes.test", "+971500000003", "Azizi", "99991"],
    ["THRIVE STATE REAL ESTATE (BRANCH)", "", "не оценено", "", "4 — малые", "2", "ALI TEST KHAN", "", "ali@x.test",
     "", "", "", "", "", "", "", "", "", "", "99992"],
    ["NOWHERE BROKERS", "", "не оценено", "", "3 — крупные и средние", "9", "", "", "", "", "", "", "", "", "", "", "",
     "", "", "99993"],
]


@pytest.fixture
def loaded(tmp_cfg, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append((text, buttons)))
    monkeypatch.setattr(tg, "system", lambda *a, **k: None)
    regroup.add_my_groups([{"agency": "Thrive State", "group": "OBG - Thrive State"},
                           {"agency": "Example Homes", "group": "Example Homes x OBG"},
                           {"agency": "Prime", "group": "OBG - Prime"}])
    regroup.set_joined_groups(["Example Homes x OBG", "OBG - Prime", "Nowhere friends", "Family"])
    f = tmp_path / "agencies.csv"
    with f.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEAD)
        w.writerows(ROWS)
    assert agencies.is_agencies_file(f) and not agencies.is_agencies_file(tmp_path / "nope.csv")
    res = agencies.import_file(f)
    return sent, res


def test_marks_groups(loaded):
    _, res = loaded
    assert res == {"loaded": 3, "in": 1, "obg": 1, "none": 1}
    assert agencies.get("99991")["grp"] == "in" and agencies.get("99992")["grp"] == "obg"
    assert agencies.get("99992")["grp_name"] == "OBG - Thrive State" and agencies.get("99993")["grp"] == "none"


def test_card_and_search(loaded):
    sent, _ = loaded
    agencies.show("example homes")
    text, buttons = sent[-1]
    assert "EXAMPLE HOMES" in text and "ты в группе сейчас" in text and "John Sample Doe" in text
    urls = [b["url"] for r in buttons for b in r]
    assert "https://wa.me/971500000001" in urls and "https://wa.me/971500000003" in urls
    assert not any("97140000002" in u for u in urls)  # городской номер — не WhatsApp
    agencies.show("zzz")
    assert "нет" in sent[-1][0]


def test_export_sorted(loaded, tmp_cfg):
    import openpyxl
    rows = list(openpyxl.load_workbook(agencies.export()).worksheets[0].iter_rows(values_only=True))
    assert rows[0][0] == "Агентство" and rows[1][0].startswith("THRIVE") and rows[1][1].startswith("была в OBG")
    assert rows[2][1].startswith("есть") and rows[3][1] == "нет"


def test_import_from_sheet_link(tmp_cfg, monkeypatch):
    monkeypatch.setattr(tg, "system", lambda *a, **k: None)
    sheet = "# лист gid=0\n" + ",".join(HEAD) + "\n" + ",".join(ROWS[2]) + "\n"
    monkeypatch.setattr(regroup, "gsheet_csvs", lambda url: ["# лист gid=5\nx,y\n1,2\n", sheet])
    assert agencies.import_file("https://docs.google.com/spreadsheets/d/FAKEFAKEFAKEFAKEFAKE00/edit")["loaded"] == 1


def test_sheet_link_message_loads_without_ai(tmp_cfg, monkeypatch):
    from fu import assistant, bot
    sent, got = [], []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append(text))
    monkeypatch.setattr(tg, "spawn", lambda fn, *a: fn(*a))
    monkeypatch.setattr(assistant, "handle", lambda t: got.append(t))
    monkeypatch.setattr(agencies, "import_file", lambda url: got.append(("import", url)) or {"in": 1, "obg": 2, "none": 3})
    link = "https://docs.google.com/spreadsheets/d/FAKEFAKEFAKEFAKEFAKE00/edit?usp=sharing"
    bot.on_text({"chat": {"id": tmp_cfg.tg_owner_id}, "from": {"id": tmp_cfg.tg_owner_id}, "message_id": 1,
                 "text": "загрузи список агентств " + link})
    assert got == [("import", link)] and "Агентств в списке: 6" in sent[-1]


def test_newest_sheet_wins_and_six_reps(tmp_cfg, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append((text, buttons)))
    monkeypatch.setattr(tg, "system", lambda *a, **k: None)
    old = "# лист gid=9\n" + ",".join(HEAD) + "\n" + ",".join(ROWS[2]) + "\n"
    head = ["Агентство", "Приоритет", "Брокеров", "Представитель 1", "Роль 1", "Телефон 1", "Email 1",
            "Представитель 5", "Роль 5", "Телефон 5", "Email 5"] + ["x%d" % i for i in range(12)] + [agencies.KEY_COL]
    row = ["NOWHERE BROKERS", "3 — крупные и средние", "9", "ANN ONE", "CEO", "+971500000011", "", "BOB FIVE",
           "head of sales", "+971500000015", ""] + [""] * 12 + ["99993"]
    new = "# лист gid=0\n" + ",".join(head) + "\n" + ",".join(row) + "\n"
    monkeypatch.setattr(regroup, "gsheet_csvs", lambda url: [old, new])
    agencies.import_file("https://docs.google.com/spreadsheets/d/FAKEFAKEFAKEFAKEFAKE00/edit")
    agencies.show("nowhere")
    text, buttons = sent[-1]
    assert "Ann One</b> — CEO" in text and "Bob Five</b> — head of sales" in text
    assert "https://wa.me/971500000015" in [b["url"] for r in buttons for b in r]


def test_similar_word_is_not_a_group(loaded, tmp_path):
    """«Prime Vision» — не «Prime», а слово из названия чужой группы WhatsApp не делает агентство «в группе»."""
    f = tmp_path / "more.csv"
    rows = [["PRIME VISION REAL ESTATE"] + [""] * 18 + ["88801"], ["PRIME REAL ESTATE L.L.C"] + [""] * 18 + ["88802"],
            ["THRIVE STATE INTERNATIONAL"] + [""] * 18 + ["88803"]]
    with f.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEAD)
        w.writerows(rows)
    agencies.import_file(f)
    assert agencies.get("88801")["grp"] == "none"   # похожее слово
    assert agencies.get("88802")["grp"] == "in"     # то же агентство
    assert agencies.get("88803")["grp"] == "obg"    # название начинается с названия из её списка
    assert agencies.get("99993")["grp"] == "none"   # «Nowhere friends» — не группа агентства из её списка
