"""Телефонная книга Аиды (.vcf) -> Excel для обзвона: все контакты, ссылка WhatsApp, колонки для отметок.
Файл остаётся на сервере и уходит только Аиде в Telegram."""
from __future__ import annotations

import re
from pathlib import Path

from . import phones
from .config import CFG

HEAD = ["№", "Имя", "Телефон", "Другие телефоны", "Компания", "Кто это (из названия)", "Email", "WhatsApp",
        "Звонила (дата)", "Результат", "Комментарий", "Следующий шаг", "Когда вернуться"]
WIDTH = [5, 32, 18, 22, 26, 24, 26, 12, 14, 18, 50, 28, 14]
RESULTS = "Дозвонилась,Не ответил,Перезвонить,Написала в WhatsApp,Не актуально,Неверный номер"


def _unq(s: str) -> str:
    """Имена в vCard бывают в quoted-printable (=D0=90…) — превращаем в обычный текст."""
    import quopri
    try:
        return quopri.decodestring(s.encode("latin-1", "ignore")).decode("utf-8", "replace")
    except Exception:
        return s


def _val(card: str, field: str) -> list[str]:
    out = []
    for m in re.finditer(rf"(?im)^(?:item\d+\.)?{field}([^:\n]*):(.*)$", card):
        v = m.group(2).strip()
        if "QUOTED-PRINTABLE" in m.group(1).upper():
            v = _unq(v)
        out.append(v.replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").strip())
    return out


def parse(text: str) -> list[dict]:
    """Все контакты книги: один контакт — одна строка, без дублей по первому номеру."""
    from . import regroup
    seen, out = set(), []
    for card in re.split(r"(?i)END:VCARD", text):
        if "BEGIN:VCARD" not in card.upper():
            continue
        card = re.sub(r"=\r?\n", "", card)          # перенос quoted-printable
        card = re.sub(r"\r?\n[ \t]", "", card)      # перенос длинных строк
        name = (_val(card, "FN") or [""])[0]
        if not name:
            n = (_val(card, "N") or [""])[0].split(";")
            name = " ".join(x for x in (n[1:2] + n[0:1]) if x).strip()
        tels = []
        for t in _val(card, "TEL"):
            d = phones.normalize(t, CFG.default_country_code)
            if d and d not in tels:
                tels.append(d)
        if not tels or tels[0] in seen:
            continue
        seen.add(tels[0])
        org = (_val(card, "ORG") or [""])[0].split(";")[0].strip()
        person, agency = regroup.parse_contact_name(name)
        out.append({"name": name or "(без имени)", "phone": tels[0], "more": tels[1:], "org": org or agency,
                    "who": f"агент, {agency}" if agency else "", "email": ", ".join(_val(card, "EMAIL")[:2])})
    out.sort(key=lambda r: r["name"].lower())
    return out


def latest_vcf() -> Path | None:
    # самый большой из присланных: полная книга больше, чем отдельные карточки контактов
    files = sorted((CFG.data_dir / "files").glob("*.vcf"), key=lambda p: (p.stat().st_size, p.stat().st_mtime))
    return files[-1] if files else None


def build(path: str | Path | None = None) -> tuple[Path, int]:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    src = Path(path) if path else latest_vcf()
    if not src or not src.exists():
        raise FileNotFoundError("нет файла контактов (.vcf)")
    rows = parse(src.read_text(encoding="utf-8", errors="replace"))
    if not rows:
        raise ValueError("в файле не нашлось контактов с телефонами")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Контакты"
    ws.append(HEAD)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E78")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for i, r in enumerate(rows, 1):
        ws.append([i, r["name"], "+" + r["phone"], ", ".join("+" + x for x in r["more"]), r["org"], r["who"],
                   r["email"], "написать", "", "", "", "", ""])
        link = ws.cell(row=i + 1, column=8)
        link.hyperlink = phones.wa_link(r["phone"])
        link.font = Font(color="0563C1", underline="single")
        ws.cell(row=i + 1, column=11).alignment = Alignment(wrap_text=True, vertical="top")
    for i, w in enumerate(WIDTH, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(HEAD))}{len(rows) + 1}"
    dv = DataValidation(type="list", formula1=f'"{RESULTS}"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"J2:J{len(rows) + 1}")
    out = CFG.data_dir / "files" / "contacts_calls.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out, len(rows)


SHEET_TAB = "Обзвон"


def _row(i: int, r: dict) -> list:
    return [i, r["name"], "+" + r["phone"], ", ".join("+" + x for x in r["more"]), r["org"], r["who"], r["email"],
            phones.wa_link(r["phone"]), "", "", "", "", ""]


def to_gsheet(rows: list[dict], sh=None) -> tuple[str, int]:
    """Лист «Обзвон» в Google-таблице Аиды. Уже записанные строки (и её комментарии) не трогаем — только
    дописываем контакты, которых на листе ещё нет. -> (ссылка на лист, сколько добавлено)."""
    if sh is None:
        if not CFG.contacts_sheet_id:
            raise RuntimeError("Google-таблица не подключена")
        import gspread
        sh = gspread.service_account(filename=CFG.google_sa_json).open_by_key(CFG.contacts_sheet_id)
    try:
        ws = sh.worksheet(SHEET_TAB)
    except Exception:
        ws = sh.add_worksheet(title=SHEET_TAB, rows=len(rows) + 50, cols=len(HEAD))
    have = ws.get_all_values()
    if not have:
        ws.update(values=[HEAD], range_name="A1", value_input_option="USER_ENTERED")
        try:
            ws.freeze(rows=1, cols=2)
            ws.format("A1:M1", {"textFormat": {"bold": True}})
        except Exception:
            pass
        have = [HEAD]
    known = {re.sub(r"\D", "", (x[2] if len(x) > 2 else "")) for x in have[1:]}
    new = [r for r in rows if r["phone"] not in known]
    if new:
        start = len(have)
        ws.append_rows([_row(start + i, r) for i, r in enumerate(new)], value_input_option="USER_ENTERED")
    return f"https://docs.google.com/spreadsheets/d/{sh.id}/edit#gid={ws.id}", len(new)


def send(path: str | Path | None = None) -> None:
    from . import tg
    try:
        out, n = build(path)
    except FileNotFoundError:
        tg.send("Мне нужен файл контактов из телефона (.vcf). iPhone: Контакты → Списки → нажми и держи «Все контакты» "
                "→ Экспортировать → отправь файл мне сюда. Android: Контакты → Управление → Экспорт в файл.")
        return
    except Exception as e:
        tg.send(f"Таблица контактов не получилась: {tg.esc(str(e)[:200])}")
        return
    try:  # то же самое — листом в её Google-таблице (доступ только у неё; ссылка уходит только ей в Telegram)
        src = Path(path) if path else latest_vcf()
        url, added = to_gsheet(parse(src.read_text(encoding="utf-8", errors="replace")))
        tg.send(f"📊 Google-таблица: лист «{SHEET_TAB}» — добавлено контактов: {added}. Твои комментарии при "
                "повторной загрузке не стираются, дописываются только новые номера.",
                [[{"text": "Открыть лист «Обзвон»", "url": url}]])
    except Exception as e:
        tg.system(f"callsheet gsheet: {str(e)[:150]}")
        tg.send("В Google-таблицу записать не получилось — пока пользуйся файлом Excel ниже.")
    tg.send_file(out, f"📒 Контакты для обзвона: {n}. В колонке «Результат» — выпадающий список, «WhatsApp» открывает "
                      "чат. Чтобы вести в Google Таблицах: загрузи файл на Google Диск и открой.")
