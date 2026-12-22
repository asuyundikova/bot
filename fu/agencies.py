"""Список агентств ОАЭ с представителями (файл из чата «База агентств») — справочник в боте.

Файл Аида присылает боту документом (CSV или Excel с колонкой «Номер офиса DLD (ORN)»). По каждому агентству
ставится отметка: «ты в группе сейчас» (по названиям групп WhatsApp), «группа была в OBG» (её Excel групп),
«группы не было». Только деловые контакты агентств; бот по этому списку сам никому не пишет.
"""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

from . import db, phones, tg
from .config import CFG

KEY_COL = "Номер офиса DLD (ORN)"
GROUP_COL = "Группа с агентством (есть / нет)"
LABEL = {"in": "есть — ты в группе сейчас", "obg": "была в OBG — надо вернуться", "none": "нет"}
ICON = {"in": "✅", "obg": "↩️", "none": "➖"}
ORDER = {"obg": 0, "in": 1, "none": 2}


def _ensure():
    with db.conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS agencies (
            orn TEXT PRIMARY KEY, name TEXT, akey TEXT, priority INTEGER, brokers INTEGER, row TEXT,
            grp TEXT DEFAULT 'none', grp_name TEXT DEFAULT '');
        CREATE INDEX IF NOT EXISTS agencies_akey ON agencies(akey);
        """)


def _key(name: str) -> str:
    from . import regroup
    return regroup.agency_key(re.sub(r"\(?\bbranch\b\)?", " ", name or "", flags=re.I))


def _rows(path: Path) -> list[dict]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
        it = ws.iter_rows(values_only=True)
        head = [str(h or "").strip() for h in next(it, [])]
        return [{h: ("" if v is None else str(v).strip()) for h, v in zip(head, r)} for r in it if any(r)]
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(io.StringIO(text))]


def is_agencies_file(path: Path) -> bool:
    try:
        if path.suffix.lower() in (".xlsx", ".xlsm"):
            import openpyxl
            ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
            head = [str(h or "") for h in next(ws.iter_rows(values_only=True), [])]
            return KEY_COL in head
        if path.suffix.lower() in (".csv", ".txt"):
            with path.open(encoding="utf-8-sig", errors="replace") as f:
                return KEY_COL in f.readline()
    except Exception:
        return False
    return False


def _int(s) -> int:
    m = re.search(r"\d+", str(s or ""))
    return int(m.group()) if m else 0


def _url_rows(url: str) -> list[dict]:
    """Google Таблица по ссылке: берём лист со списком агентств; если таких несколько (осталась старая
    версия) — тот, где больше колонок."""
    from . import regroup
    best: tuple[int, str] | None = None
    for text in regroup.gsheet_csvs(url):
        body = (text.split("\n", 1)[1] if text.startswith("# лист") else text).lstrip("\ufeff")
        head = next(csv.reader(io.StringIO(body)), [])
        if KEY_COL in [h.strip() for h in head] and (best is None or len(head) > best[0]):
            best = (len(head), body)
    if not best:
        raise RuntimeError("в таблице нет листа со списком агентств (колонка «%s»)" % KEY_COL)
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(io.StringIO(best[1]))]


def import_file(path: str | Path) -> dict:
    _ensure()
    src = _url_rows(str(path)) if str(path).startswith("http") else _rows(Path(path))
    rows = [r for r in src if r.get(KEY_COL) and r.get("Агентство")]
    with db.conn() as c:
        for r in rows:
            c.execute("INSERT INTO agencies(orn, name, akey, priority, brokers, row) VALUES(?,?,?,?,?,?) "
                      "ON CONFLICT(orn) DO UPDATE SET name=excluded.name, akey=excluded.akey, "
                      "priority=excluded.priority, brokers=excluded.brokers, row=excluded.row",
                      (r[KEY_COL], r["Агентство"], _key(r["Агентство"]), _int(r.get("Приоритет")) or 4,
                       _int(r.get("Брокеров")), json.dumps(r, ensure_ascii=False)))
    return {"loaded": len(rows), **mark_groups()}


def mark_groups() -> dict:
    """Отметка по каждому агентству: в группе сейчас / группа была в OBG / группы не было.
    «В группе» и «была в OBG» — только для агентств из списка групп Аиды (её Excel): название совпадает целиком
    или начинается с него. Просто похожее слово в названии какой-то группы WhatsApp отметкой не считается."""
    from . import regroup
    _ensure()
    regroup._ensure()
    subjects = regroup.joined_groups()
    with db.conn() as c:
        obg: dict[str, list[str]] = {}
        for r in c.execute("SELECT agency_key, group_name, agency FROM rg_groups WHERE agency_key!=''"):
            obg.setdefault(r["agency_key"], []).append(r["group_name"] or r["agency"])
        ags = [dict(r) for r in c.execute("SELECT orn, akey FROM agencies")]
    joined_cache: dict[str, str] = {}
    obg_keys = sorted(obg, key=len, reverse=True)

    def obg_key(k: str) -> str:
        if k in obg:
            return k
        # «thrive state» ↔ «thrive state international»: только когда совпадает название из двух и более слов.
        # Одно общее слово («prime», «elite», «homes») — не совпадение: так отмечались сотни чужих агентств.
        for o in obg_keys:
            short, long_ = (o, k) if len(o) <= len(k) else (k, o)
            if len(short.split()) >= 2 and len(short) >= 8 and f" {long_} ".startswith(f" {short} "):
                return o
        return ""

    out = {"in": 0, "obg": 0, "none": 0}
    upd = []
    for a in ags:
        k = a["akey"]
        if k not in joined_cache:
            ok = obg_key(k)
            hit = regroup.match_joined(ok, obg.get(ok, []), subjects) if ok else ""
            joined_cache[k] = json.dumps(["in", hit] if hit else ["obg", obg[ok][0]] if ok else ["none", ""])
        st, name = json.loads(joined_cache[k])
        out[st] += 1
        upd.append((st, name, a["orn"]))
    with db.conn() as c:
        c.executemany("UPDATE agencies SET grp=?, grp_name=? WHERE orn=?", upd)
    return out


def stats() -> dict:
    _ensure()
    with db.conn() as c:
        return {r["grp"]: r["n"] for r in c.execute("SELECT grp, count(*) n FROM agencies GROUP BY grp")}


def get(orn: str) -> dict | None:
    _ensure()
    with db.conn() as c:
        r = c.execute("SELECT * FROM agencies WHERE orn=?", (orn,)).fetchone()
    return dict(r) if r else None


def find(query: str, limit: int = 8) -> list[dict]:
    _ensure()
    q = _key(query) or (query or "").strip().lower()
    if not q:
        return []
    with db.conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM agencies WHERE akey LIKE ? OR lower(name) LIKE ? ORDER BY (akey=?) DESC, priority, "
            "brokers DESC LIMIT ?", (f"%{q}%", f"%{(query or '').strip().lower()}%", q, limit))]
    return rows


def _mobile(ph: str) -> str:
    d = re.sub(r"\D", "", ph or "")
    return d if re.fullmatch(r"9715\d{8}", d) else ""


def _wa_admin(phone: str) -> bool:
    try:
        with db.conn() as c:
            r = c.execute("SELECT role FROM rg_people WHERE phone=?", (phone,)).fetchone()
        return bool(r and r["role"] == "admin")
    except Exception:
        return False


def card(a: dict) -> tuple[str, list]:
    r = json.loads(a["row"])
    grp = f"{ICON[a['grp']]} Группа: {LABEL[a['grp']]}" + (f" («{tg.esc(a['grp_name'])}»)" if a["grp_name"] else "")
    lines = [f"🏢 <b>{tg.esc(a['name'])}</b>", grp,
             f"Приоритет: {tg.esc(r.get('Приоритет') or '—')} · брокеров: {a['brokers']}"]
    if r.get("Шанс создать группу по Samana"):
        lines.append(f"Шанс группы по Samana: {tg.esc(r['Шанс создать группу по Samana'])}"
                     + (f" — {tg.esc(r['Почему'])}" if r.get("Почему") else ""))
    buttons = []
    for i in range(1, 7):
        name, ph, em = r.get(f"Представитель {i}", ""), r.get(f"Телефон {i}", ""), r.get(f"Email {i}", "")
        if not (name or ph or em):
            continue
        role = r.get(f"Роль {i}", "")
        if _mobile(ph) and _wa_admin(_mobile(ph)):
            role = (role + ", " if role else "") + "админ группы WhatsApp"
        lines.append(f"\n👤 <b>{tg.esc(name.title() or '—')}</b>" + (f" — {tg.esc(role)}" if role else "")
                     + (f"\n📞 {tg.esc(ph)}" if ph else "")
                     + (f"\n✉️ {tg.esc(em)}" if em else ""))
        if _mobile(ph):
            buttons.append([{"text": f"💬 WhatsApp: {name.title().split(' ')[0] or ph}",
                             "url": phones.wa_link(_mobile(ph))}])
    office = [f"📞 {r['Телефон офиса']}" if r.get("Телефон офиса") else "",
              f"✉️ {r['Email офиса']}" if r.get("Email офиса") else ""]
    if any(office):
        lines.append("\nОфис: " + tg.esc(" · ".join(x for x in office if x)))
    wa = _mobile(r.get("WhatsApp офиса", ""))
    if wa:
        buttons.append([{"text": "💬 WhatsApp офиса", "url": phones.wa_link(wa)}])
    if r.get("Недорогие застройщики на сайте"):
        lines.append(f"Застройщики на сайте: {tg.esc(r['Недорогие застройщики на сайте'])}")
    return "\n".join(lines), buttons


def show(query: str) -> None:
    """Ответ в Telegram на «покажи агентство X»: одна карточка или короткий список с кнопками."""
    found = find(query)
    if not found:
        total = sum(stats().values())
        tg.send("Такого агентства в списке нет." if total else
                "Список агентств ещё не загружен — пришли мне файл со списком агентств из чата «База агентств».")
        return
    if len(found) == 1 or found[0]["akey"] == _key(query):
        text, buttons = card(found[0])
        tg.send(text, buttons)
        return
    rows = [[{"text": f"{ICON[a['grp']]} {a['name'][:45]}", "callback_data": f"ag:show:{a['orn']}"}] for a in found]
    tg.send(f"Нашла {len(found)} похожих — выбери:", rows)


def export() -> Path:
    """Тот же список Excel-файлом: отметка групп заполнена, сначала «была в OBG», потом «в группе», потом остальные."""
    import openpyxl
    _ensure()
    with db.conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM agencies")]
    rows.sort(key=lambda a: (ORDER[a["grp"]], a["priority"], -a["brokers"], a["name"]))
    head = list(json.loads(rows[0]["row"]).keys()) if rows else [KEY_COL]
    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet("Агентства")
    ws.append(head)
    for a in rows:
        r = json.loads(a["row"])
        r[GROUP_COL] = LABEL[a["grp"]] + (f": {a['grp_name']}" if a["grp_name"] else "")
        ws.append([r.get(h, "") for h in head])
    out = CFG.data_dir / "files" / "agencies_with_groups.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out


def summary_text(res: dict | None = None) -> str:
    s = res or stats()
    return (f"🏢 Агентств в списке: {sum(s.get(k, 0) for k in LABEL)}.\n"
            f"✅ ты в группе сейчас: {s.get('in', 0)}\n↩️ группа была в OBG, надо вернуться: {s.get('obg', 0)}\n"
            f"➖ группы не было: {s.get('none', 0)}\n\nНапиши название агентства — пришлю карточку с представителями. "
            "Скажи «пришли список агентств файлом» — пришлю Excel с отметками.")
