import openpyxl

from fu import callsheet, tg

VCF = """BEGIN:VCARD
VERSION:3.0
FN:Светлана agent Thrive State real estate
TEL;TYPE=CELL:+971 50 111 0001
TEL;TYPE=WORK:04 222 3333
EMAIL:sv@example.test
END:VCARD
BEGIN:VCARD
VERSION:2.1
N;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=D0=98=D0=B2=D0=B0=D0=BD=D0=BE=D0=B2;=D0=9E=D0=BB=D0=B5=D0=B3;;;
TEL;CELL:0501110002
ORG:Example Co;Sales
END:VCARD
BEGIN:VCARD
FN:Duplicate
TEL:+971501110001
END:VCARD
BEGIN:VCARD
FN:No Phone
END:VCARD
"""


def test_all_contacts_one_row_each(tmp_cfg):
    rows = callsheet.parse(VCF)
    assert [r["name"] for r in rows] == ["Олег Иванов", "Светлана agent Thrive State real estate"]
    assert rows[0]["phone"] == "971501110002" and rows[0]["org"] == "Example Co"
    assert rows[1]["more"] and rows[1]["who"] == "агент, Thrive State" and rows[1]["email"] == "sv@example.test"


def test_excel_and_bot(tmp_cfg, monkeypatch):
    d = tmp_cfg.data_dir / "files"
    d.mkdir(parents=True, exist_ok=True)
    (d / "1-book.vcf").write_text(VCF, encoding="utf-8")
    sent = []
    monkeypatch.setattr(tg, "send_file", lambda p, cap="", **k: sent.append((p, cap)))
    monkeypatch.setattr(tg, "send", lambda t, *a, **k: sent.append(t))
    callsheet.send()
    path, cap = sent[-1]
    ws = openpyxl.load_workbook(path).active
    assert "Контакты для обзвона: 2" in cap and ws.max_row == 3
    assert ws["C2"].value == "+971501110002" and ws["H2"].hyperlink.target == "https://wa.me/971501110002"
    assert [c.value for c in ws[1]][8:11] == ["Звонила (дата)", "Результат", "Комментарий"]
    (d / "1-book.vcf").unlink()
    callsheet.send()
    assert "Экспортировать" in sent[-1]  # файла нет — объясняем, как выгрузить контакты


class _WS:
    id = 7

    def __init__(self):
        self.rows = []

    def get_all_values(self):
        return [list(map(str, r)) for r in self.rows]

    def update(self, values, range_name, value_input_option=None):
        self.rows = [list(v) for v in values]

    def append_rows(self, rows, value_input_option=None):
        self.rows += rows

    def freeze(self, **k): pass
    def format(self, *a): pass


class _SH:
    id = "SHEET"

    def __init__(self):
        self.ws = None

    def worksheet(self, title):
        if not self.ws:
            raise KeyError(title)
        return self.ws

    def add_worksheet(self, **k):
        self.ws = _WS()
        return self.ws


def test_google_sheet_keeps_her_comments(tmp_cfg):
    sh, rows = _SH(), callsheet.parse(VCF)
    url, added = callsheet.to_gsheet(rows[:1], sh)
    assert added == 1 and url.endswith("#gid=7") and sh.ws.rows[0] == callsheet.HEAD
    sh.ws.rows[1][10] = "перезвонить в четверг"          # её комментарий
    _, added = callsheet.to_gsheet(rows, sh)              # книгу загрузили снова, контактов стало больше
    assert added == 1 and len(sh.ws.rows) == 3 and sh.ws.rows[1][10] == "перезвонить в четверг"
    assert callsheet.to_gsheet(rows, sh)[1] == 0
