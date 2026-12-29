"""Возврат в группы агентств после блокировки старого номера.

Источники: Excel Аиды — ЕЁ группы (только эти агентства идут в работу); общий справочник по ссылке (Google Таблица) —
только чтобы найти недостающих админов и агентов; контакты телефона (.vcf: «Светлана agent Thrive State real estate»)
— тёплые знакомые. По каждому агентству из Excel — одна карточка: самому тёплому знакомому агенту
(по переписке WhatsApp), а если таких нет — админу группы. Карточки по одной в 10, 12, 14, 16, 18 по Дубаю, до 5 в день.
Отправляет Аида: «✅ Отправить» → «Да» (через мост) или по ссылке WhatsApp; номер в карточке нажимается для звонка.
Телефоны людей хранятся только на сервере (data/), в GitHub не попадают.
"""
from __future__ import annotations

import csv
import difflib
import io
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import db, llm, phones, tg
from .config import CFG

log = logging.getLogger(__name__)
SLOTS = (10, 12, 14, 16, 18)

PEOPLE_SCHEMA = {"type": "object", "properties": {"people": {"type": "array", "items": {
    "type": "object", "properties": {
        "name": {"type": "string"}, "phone": {"type": "string"},
        "agency": {"type": "string", "description": "Агентство недвижимости"},
        "role": {"type": "string", "enum": ["admin", "agent", "other"],
                 "description": "admin — админ группы WhatsApp; agent — агент"},
        "group": {"type": "string", "description": "Название группы WhatsApp, если есть"}},
    "required": ["name", "phone", "agency", "role", "group"]}}}, "required": ["people"]}
MY_GROUPS_SCHEMA = {"type": "object", "properties": {"groups": {"type": "array", "items": {
    "type": "object", "properties": {
        "group": {"type": "string", "description": "Название группы WhatsApp"},
        "agency": {"type": "string", "description": "Агентство этой группы (из колонки или из названия группы)"},
        "admin_name": {"type": "string"}, "admin_phone": {"type": "string"}},
    "required": ["group", "agency", "admin_name", "admin_phone"]}}}, "required": ["groups"]}
TONE_SCHEMA = {"type": "object", "properties": {
    "tone": {"type": "string", "enum": ["warm", "neutral", "cold", "conflict"]},
    "note": {"type": "string", "description": "Одна строка по-русски: какие были отношения и о чём говорили"}},
    "required": ["tone", "note"]}
TEXT_SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
TONE_SCORE = {"warm": 30, "neutral": 10, "cold": -5, "conflict": -100}


# ---------- хранение ----------

def _ensure():
    with db.conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS rg_people (
            phone TEXT PRIMARY KEY, name TEXT, agency TEXT, agency_key TEXT, role TEXT, groups TEXT,
            sources TEXT, msgs INTEGER DEFAULT 0, their_msgs INTEGER DEFAULT 0, last_chat TEXT,
            tone TEXT, tone_note TEXT, warmth REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS rg_groups (
            agency_key TEXT, agency TEXT, group_name TEXT, PRIMARY KEY (agency_key, group_name));
        CREATE TABLE IF NOT EXISTS rg_targets (
            agency_key TEXT PRIMARY KEY, agency TEXT, phone TEXT, reason TEXT, tried TEXT DEFAULT '[]',
            status TEXT DEFAULT 'todo', text TEXT, card_at TEXT, sent_at TEXT, tg_message_id INTEGER);
        """)
        if "note" not in [r["name"] for r in c.execute("PRAGMA table_info(rg_targets)")]:
            c.execute("ALTER TABLE rg_targets ADD COLUMN note TEXT")  # почему не получилось вернуть в группу


_STOP = r"\b(real\s*estate|realestate|properties|property|realty|brokers?|brokerage|llc|l\.l\.c|fze|fzco|dubai|uae|" \
        r"group|недвижимость|агентство)\b"


def agency_key(name: str) -> str:
    s = (name or "").lower()
    s = re.sub(_STOP, " ", s)
    s = re.sub(r"[^\w]+", " ", s, flags=re.U)
    return " ".join(s.split())


def match_agency(name: str, known: list[str]) -> str:
    """Ключ агентства; похожие написания («Thrive State» / «Thrive State Real Estate LLC») сливаются."""
    k = agency_key(name)
    if not k:
        return ""
    if k in known:
        return k
    best = difflib.get_close_matches(k, known, n=1, cutoff=0.85)
    return best[0] if best else k


def _known_keys() -> list[str]:
    """Сначала агентства из «моих групп» — к ним притягиваются похожие написания из справочника и контактов."""
    with db.conn() as c:
        mine = [r["agency_key"] for r in c.execute("SELECT DISTINCT agency_key FROM rg_groups WHERE agency_key!=''")]
        rest = [r["agency_key"] for r in c.execute("SELECT DISTINCT agency_key FROM rg_people WHERE agency_key!=''")]
    return mine + [k for k in rest if k not in mine]


def add_my_groups(groups: list[dict]) -> dict:
    """Excel Аиды: группы, в которых она была. Только эти агентства идут в работу."""
    _ensure()
    known = _known_keys()
    n = 0
    admins = []
    with db.conn() as c:
        for g in groups:
            if not (g.get("group") or g.get("agency")):
                continue
            key = match_agency(g.get("agency") or g.get("group"), known)
            if key and key not in known:
                known.append(key)
            c.execute("INSERT OR IGNORE INTO rg_groups(agency_key, agency, group_name) VALUES(?,?,?)",
                      (key, g.get("agency") or g.get("group"), (g.get("group") or "").strip()))
            n += 1
            if g.get("admin_phone"):
                admins.append({"name": g.get("admin_name", ""), "phone": g["admin_phone"], "role": "admin",
                               "agency": g.get("agency") or g.get("group"), "group": g.get("group", "")})
    if admins:
        add_people(admins, "my_groups")
    return {"groups": n}


def add_people(people: list[dict], source: str) -> dict:
    _ensure()
    known = _known_keys()
    added = updated = 0
    with db.conn() as c:
        for p in people:
            ph = phones.normalize(p.get("phone"), CFG.default_country_code)
            if not ph:
                continue
            key = match_agency(p.get("agency", ""), known)
            if key and key not in known:
                known.append(key)
            cur = c.execute("SELECT * FROM rg_people WHERE phone=?", (ph,)).fetchone()
            group = (p.get("group") or "").strip()
            if cur:
                groups = sorted(set(json.loads(cur["groups"] or "[]")) | ({group} if group else set()))
                srcs = sorted(set(json.loads(cur["sources"] or "[]")) | {source})
                role = "admin" if "admin" in (cur["role"], p.get("role")) else (cur["role"] or p.get("role"))
                c.execute("UPDATE rg_people SET name=COALESCE(NULLIF(name,''),?), agency=COALESCE(NULLIF(agency,''),?),"
                          " agency_key=COALESCE(NULLIF(agency_key,''),?), role=?, groups=?, sources=? WHERE phone=?",
                          (p.get("name", ""), p.get("agency", ""), key, role,
                           json.dumps(groups, ensure_ascii=False), json.dumps(srcs), ph))
                updated += 1
            else:
                c.execute("INSERT INTO rg_people(phone,name,agency,agency_key,role,groups,sources) VALUES(?,?,?,?,?,?,?)",
                          (ph, p.get("name", ""), p.get("agency", ""), key, p.get("role") or "agent",
                           json.dumps([group] if group else [], ensure_ascii=False), json.dumps([source])))
                added += 1
    return {"added": added, "updated": updated}


# ---------- импорт ----------

_CONTACT_RX = re.compile(r"^(?P<name>.+?)\s+(?:agent|агент|broker|брокер)\s+(?P<agency>.+?)"
                         r"(?:\s+(?:real\s*estate|недвижимость))?\s*$", re.I)


def parse_contact_name(full: str) -> tuple[str, str]:
    """«Светлана agent Thrive State real estate» -> ("Светлана", "Thrive State"); не агент -> ("", "")."""
    m = _CONTACT_RX.match((full or "").strip())
    if not m:
        return "", ""
    return m.group("name").strip(), m.group("agency").strip()


def parse_vcf(text: str) -> list[dict]:
    out = []
    for card in re.split(r"(?i)END:VCARD", text):
        if "BEGIN:VCARD" not in card.upper():
            continue
        card = re.sub(r"\r?\n[ \t]", "", card)  # перенос длинных строк vCard
        fn = re.search(r"(?im)^FN[^:]*:(.*)$", card)
        org = re.search(r"(?im)^ORG[^:]*:(.*)$", card)
        tels = re.findall(r"(?im)^(?:item\d+\.)?TEL[^:]*:(.*)$", card)
        full = (fn.group(1).strip() if fn else "").replace("\\,", ",")
        name, agency = parse_contact_name(full)
        if not agency and org and re.search(r"(?i)agent|агент|real\s*estate", full + org.group(1)):
            name, agency = full, org.group(1).split(";")[0].strip()
        if not agency:
            continue
        for t in tels:
            out.append({"name": name, "phone": t.strip(), "agency": agency, "role": "agent", "group": ""})
    return out


def _file_text(path: Path) -> str:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        out = io.StringIO()
        w = csv.writer(out)
        for ws in wb.worksheets:
            w.writerow([f"# лист {ws.title}"])
            for row in ws.iter_rows(values_only=True):
                if any(v is not None for v in row):
                    w.writerow(["" if v is None else v for v in row])
        return out.getvalue()
    return path.read_text(encoding="utf-8", errors="replace")


def _extract_people(text: str) -> list[dict]:
    people = []
    lines = text.splitlines()
    for i in range(0, len(lines), 400):  # большие таблицы — частями
        chunk = "\n".join(lines[i:i + 400])
        if not chunk.strip():
            continue
        res = llm.ask_json("Из этого списка достань людей, связанных с агентствами недвижимости и группами WhatsApp: "
                           "имя, телефон, агентство, роль (admin — админ группы, agent — агент), название группы. "
                           "Ничего не выдумывай; без телефона — пропусти.\n\n" + chunk, PEOPLE_SCHEMA)
        people += res.get("people") or []
    return people


def gsheet_csvs(url: str) -> list[str]:
    """Все листы таблицы Google (доступ «по ссылке») как CSV. Работает на сервере."""
    import requests
    m = re.search(r"/d/([a-zA-Z0-9_-]{20,})", url)
    if not m:
        raise ValueError("не похоже на ссылку Google Таблицы")
    sid = m.group(1)
    page = requests.get(f"https://docs.google.com/spreadsheets/d/{sid}/htmlview", timeout=40).text
    gids = list(dict.fromkeys(re.findall(r"gid=(\d+)", url + page))) or ["0"]
    out = []
    for gid in gids[:30]:
        r = requests.get(f"https://docs.google.com/spreadsheets/d/{sid}/export?format=csv&gid={gid}", timeout=60)
        if r.ok and "text/csv" in r.headers.get("content-type", ""):
            out.append(f"# лист gid={gid}\n" + r.content.decode("utf-8", errors="replace"))
    if not out:
        raise RuntimeError("таблица не открылась: включи доступ «Все, у кого есть ссылка — читатель»")
    return out


def _extract_my_groups(text: str) -> list[dict]:
    out = []
    lines = text.splitlines()
    for i in range(0, len(lines), 400):
        chunk = "\n".join(lines[i:i + 400])
        if chunk.strip():
            out += llm.ask_json("Это список групп WhatsApp агентств недвижимости, в которых состояла Аида. Для каждой "
                                "группы: название, агентство (из колонки или из названия группы), админ и его телефон, "
                                "если есть. Ничего не выдумывай.\n\n" + chunk, MY_GROUPS_SCHEMA).get("groups") or []
    return out


def import_source(path_or_url: str, kind: str = "") -> dict:
    """kind: my_groups — Excel с группами Аиды (что возвращаем); directory — общий справочник (ссылка на таблицу:
    только чтобы найти недостающие контакты); contacts — контакты телефона (.vcf). По умолчанию: ссылка — directory,
    .vcf — contacts, другой файл — my_groups."""
    _ensure()
    is_url = path_or_url.startswith("http")
    p = None if is_url else Path(path_or_url)
    kind = kind or ("directory" if is_url else "contacts" if p.suffix.lower() == ".vcf" else "my_groups")
    found = 0
    if kind == "my_groups":
        groups = _extract_my_groups("\n\n".join(gsheet_csvs(path_or_url)) if is_url else _file_text(p))
        found = len(groups)
        r = add_my_groups(groups)
    else:
        if kind == "contacts":
            people = parse_vcf(p.read_text(encoding="utf-8", errors="replace"))
        else:
            texts = gsheet_csvs(path_or_url) if is_url else [_file_text(p)]
            people = [x for t in texts for x in _extract_people(t)]
        found = len(people)
        r = add_people(people, kind)
    rescore()
    plan()
    return {**r, "kind": kind, "found": found, **summary()}


# совместимость со старым названием действия
import_list = import_source


# ---------- теплота связи ----------

def _chat_stats(phone: str) -> tuple[int, int, str]:
    from . import wa_live
    recs = wa_live._load_chat(phone)
    total = len(recs)
    theirs = sum(1 for r in recs if not r["fromMe"])
    last = datetime.fromtimestamp(recs[-1]["ts"]).strftime("%Y-%m-%d") if recs else ""
    if not recs:  # экспорт чата из старого номера тоже считается
        f = CFG.chats_dir / f"{phone}.txt"
        if f.exists():
            lines = f.read_text(encoding="utf-8").splitlines()
            total = len(lines)
            theirs = sum(1 for l in lines if "| Я (Аида):" not in l)
            last = lines[-1][:10] if lines else ""
    return total, theirs, last


def warmth(msgs: int, theirs: int, last: str, tone: str | None) -> float:
    if not msgs:
        return 0.0
    score = min(msgs, 60) * 0.5 + min(theirs, 30) * 1.0
    if theirs == 0:
        score -= 20  # писала только Аида
    if last:
        days = (datetime.now() - datetime.strptime(last[:10], "%Y-%m-%d")).days
        score += max(0, 20 - days / 18)  # свежее общение — теплее
    return score + TONE_SCORE.get(tone or "", 0)


def rescore(with_tone: bool = True, tone_top: int = 3) -> None:
    """Пересчитать теплоту; тон переписки (Claude) — только для лучших по агентству, чтобы не тратить лимиты."""
    _ensure()
    from . import wa_live
    with db.conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM rg_people")]
    by_agency: dict[str, list[dict]] = {}
    for r in rows:
        r["msgs"], r["their_msgs"], r["last_chat"] = _chat_stats(r["phone"])
        r["warmth"] = warmth(r["msgs"], r["their_msgs"], r["last_chat"], r.get("tone"))
        by_agency.setdefault(r["agency_key"], []).append(r)
    with db.conn() as c:
        mine = {r["agency_key"] for r in c.execute("SELECT DISTINCT agency_key FROM rg_groups")}
    if with_tone:
        for key, people in by_agency.items():
            if key not in mine:
                continue  # справочник: тон считаем только для нужных агентств
            for r in sorted(people, key=lambda x: x["warmth"], reverse=True)[:tone_top]:
                if r["msgs"] >= 3 and not r.get("tone"):
                    chat = wa_live.to_chat(r["phone"])
                    text = chat.render(limit_chars=6000) if chat else ""
                    if not text and (CFG.chats_dir / f"{r['phone']}.txt").exists():
                        text = (CFG.chats_dir / f"{r['phone']}.txt").read_text(encoding="utf-8")[-6000:]
                    if text:
                        try:
                            t = llm.ask_json("Оцени отношения Аиды с этим человеком по переписке.\n\n" + text,
                                             TONE_SCHEMA, model="haiku")
                            r["tone"], r["tone_note"] = t["tone"], t["note"]
                            r["warmth"] = warmth(r["msgs"], r["their_msgs"], r["last_chat"], r["tone"])
                        except Exception as e:
                            log.warning("tone %s: %s", r["phone"], e)
    with db.conn() as c:
        for r in rows:
            c.execute("UPDATE rg_people SET msgs=?, their_msgs=?, last_chat=?, tone=?, tone_note=?, warmth=? "
                      "WHERE phone=?", (r["msgs"], r["their_msgs"], r["last_chat"], r.get("tone"),
                                        r.get("tone_note"), r["warmth"], r["phone"]))


def candidates(agency_key_: str, exclude: list[str] = ()) -> list[dict]:
    """Порядок: тёплые агенты (была живая переписка, не конфликт), потом админы, потом остальные агенты."""
    with db.conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM rg_people WHERE agency_key=?", (agency_key_,))]
    rows = [r for r in rows if r["phone"] not in exclude and r.get("tone") != "conflict"]
    warm = sorted([r for r in rows if r["warmth"] >= 8 and r["their_msgs"] > 0], key=lambda r: -r["warmth"])
    admins = sorted([r for r in rows if r["role"] == "admin" and r not in warm], key=lambda r: -r["warmth"])
    rest = sorted([r for r in rows if r not in warm and r not in admins], key=lambda r: -r["warmth"])
    return warm + admins + rest


def _reason(r: dict) -> str:
    if r["warmth"] >= 8 and r["their_msgs"] > 0:
        bits = [f"тёплый контакт: {r['msgs']} сообщ. в переписке"]
        if r.get("last_chat"):
            bits.append(f"последнее {r['last_chat']}")
        if r.get("tone_note"):
            bits.append(r["tone_note"])
        return "; ".join(bits)
    if r["role"] == "admin":
        return "знакомых агентов в этом агентстве нет — пишем админу группы"
    return "переписки не было; лучшего контакта в агентстве нет"


def plan() -> None:
    """По каждому агентству — цель (если ещё не начата)."""
    _ensure()
    with db.conn() as c:
        # в работу идут только агентства из Excel Аиды («мои группы»)
        keys = [(r["agency_key"], r["agency"]) for r in c.execute(
            "SELECT agency_key, MAX(agency) agency FROM rg_groups WHERE agency_key!='' GROUP BY agency_key")]
        for key, agency in keys:
            t = c.execute("SELECT * FROM rg_targets WHERE agency_key=?", (key,)).fetchone()
            if t and t["status"] != "todo":
                continue
            cands = candidates(key, json.loads(t["tried"]) if t else [])
            if not cands:
                continue
            best = cands[0]
            c.execute("INSERT INTO rg_targets(agency_key, agency, phone, reason) VALUES(?,?,?,?) "
                      "ON CONFLICT(agency_key) DO UPDATE SET phone=excluded.phone, reason=excluded.reason",
                      (key, agency, best["phone"], _reason(best)))
    apply_joined()


def _norm_group(s: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", (s or "").lower(), flags=re.U).split())


def joined_groups() -> list[str]:
    """Названия групп WhatsApp, в которых Аида состоит сейчас (со всех привязанных номеров)."""
    data = db.kv_get("wa_groups", {}) or {}
    return sorted({g for v in data.values() for g in v.get("subjects", [])})


def match_joined(agency_key_: str, my_group_names: list[str], subjects: list[str]) -> str:
    """Название группы WhatsApp, в которой Аида уже состоит и которая относится к агентству; '' — не нашли."""
    norm = [(s, _norm_group(s)) for s in subjects]
    for g in my_group_names:  # группа из её Excel: то же название (или почти)
        ng = _norm_group(g)
        if len(ng) < 4:
            continue
        for s, ns in norm:
            if ng == ns or (len(ng) >= 6 and (ng in ns or ns in ng) and len(ns) >= 6) \
                    or difflib.SequenceMatcher(None, ng, ns).ratio() >= 0.88:
                return s
    key = (agency_key_ or "").strip()
    if len(key) >= 5:  # в названии группы есть название агентства целыми словами
        for s, ns in norm:
            if f" {key} " in f" {ns} ":
                return s
    return ""


def set_joined_groups(subjects: list[str], inst: str = "") -> int:
    data = db.kv_get("wa_groups", {}) or {}
    data[inst or "main"] = {"subjects": sorted(set(subjects)), "at": datetime.now().strftime("%Y-%m-%d %H:%M")}
    db.kv_set("wa_groups", data)
    return apply_joined()


def apply_joined() -> int:
    """Агентства, в чьих группах Аида уже есть, снимаются с очереди; уже присланные карточки гаснут."""
    _ensure()
    if samana():  # группа OBG теперь не причина пропускать агентство: там как раз самые тёплые контакты
        return 0
    subjects = joined_groups()
    if not subjects:
        return 0
    n = back = 0
    with db.conn() as c:
        targets = [dict(r) for r in c.execute("SELECT * FROM rg_targets WHERE status IN ('todo','card')")]
        was_joined = [dict(r) for r in c.execute("SELECT * FROM rg_targets WHERE status='joined'")]
        groups: dict[str, list[str]] = {}
        for r in c.execute("SELECT agency_key, group_name FROM rg_groups WHERE group_name!=''"):
            groups.setdefault(r["agency_key"], []).append(r["group_name"])
    for t in targets:
        hit = match_joined(t["agency_key"], groups.get(t["agency_key"], []), subjects)
        if hit:
            update(t["agency_key"], status="joined", reason=f"уже в группе «{hit}»")
            n += 1
    # снятые раньше как «уже в группе», но группы среди действующих больше нет (Аиду оттуда удалили,
    # название просто осталось в списке WhatsApp) — возвращаем в очередь
    for t in was_joined:
        if not match_joined(t["agency_key"], groups.get(t["agency_key"], []), subjects):
            cands = candidates(t["agency_key"], json.loads(t.get("tried") or "[]"))
            kw = {"phone": cands[0]["phone"], "reason": _reason(cands[0])} if cands else {"reason": ""}
            update(t["agency_key"], status="todo", tg_message_id=None, text=None, card_at=None, **kw)
            back += 1
    if n or back:
        tg.system(f"regroup: {n} agencies skipped (already in their groups), {back} returned to the queue")
    return n


def summary() -> dict:
    _ensure()
    with db.conn() as c:
        agencies = c.execute("SELECT count(*) FROM rg_targets").fetchone()[0]
        warm = c.execute("SELECT count(*) FROM rg_targets WHERE reason LIKE 'тёплый%'").fetchone()[0]
        admin = c.execute("SELECT count(*) FROM rg_targets WHERE reason LIKE '%админу%'").fetchone()[0]
        people = c.execute("SELECT count(*) FROM rg_people").fetchone()[0]
        my = [r["agency"] for r in c.execute(
            "SELECT MAX(agency) agency FROM rg_groups g WHERE NOT EXISTS "
            "(SELECT 1 FROM rg_targets t WHERE t.agency_key=g.agency_key) GROUP BY agency_key")]
        groups = c.execute("SELECT count(*) FROM rg_groups").fetchone()[0]
        joined = c.execute("SELECT count(*) FROM rg_targets WHERE status='joined'").fetchone()[0]
    return {"people": people, "my_groups": groups, "agencies": agencies, "via_warm": warm, "via_admin": admin,
            "no_contact": my, "already_in": joined}


# ---------- карточки ----------

FAIL = {"f1": "Группы больше нет", "f2": "Компания закрылась", "f3": "Отказали добавить",
        "f4": "Не отвечают", "f5": "Человек там больше не работает"}


def fail(key: str, note: str) -> dict:
    """Не получилось вернуть в группу: агентство уходит из очереди, причина остаётся в карточке и в выгрузке."""
    return update(key, status="failed", note=note.strip()[:200])


def settings() -> dict:
    return db.kv_get("regroup_settings", {}) or {}


STATUS_RU = {"todo": "в очереди", "card": "карточка у тебя в чате", "queued": "отправляется", "sent": "написала",
             "replied": "ответили", "skipped": "пропущено", "removed": "убрано", "joined": "уже в группе",
             "failed": "не получилось", "failing": "карточка у тебя в чате"}


def export_groups(admins: bool = False):
    """Excel: все группы Аиды из её списка — названия и статус; с admins=True ещё имена и номера
    админов группы по каждому агентству (до трёх). Файл с номерами уходит только Аиде в Telegram."""
    import openpyxl
    from openpyxl.styles import Font
    _ensure()
    subjects = joined_groups()
    with db.conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT g.group_name, g.agency, g.agency_key, t.status, t.note FROM rg_groups g "
            "LEFT JOIN rg_targets t ON t.agency_key=g.agency_key ORDER BY lower(g.agency), lower(g.group_name)")]
    by_agency: dict[str, list] = {}
    if admins:
        with db.conn() as c:
            for p in c.execute("SELECT agency_key, name, phone FROM rg_people WHERE role='admin' AND agency_key!='' "
                               "ORDER BY warmth DESC, name"):
                by_agency.setdefault(p["agency_key"], []).append((p["name"] or "", "+" + p["phone"]))
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Мои группы"
    head = ["№", "Группа", "Агентство", "Я сейчас в группе", "Что с ней", "Причина, если не получилось"]
    if admins:
        head += [f"Админ {i} — {x}" for i in (1, 2, 3) for x in ("имя", "номер")]
    ws.append(head)
    for c_ in ws[1]:
        c_.font = Font(bold=True)
    with_admin = 0
    for i, r in enumerate(rows, 1):
        name = r["group_name"] or f"OBG - {r['agency']}"
        inside = bool(subjects) and match_joined(r["agency_key"], [r["group_name"]] if r["group_name"] else [], subjects)
        row = [i, name, r["agency"], "да" if inside else "нет", STATUS_RU.get(r["status"] or "", ""), r["note"] or ""]
        if admins:
            ppl = by_agency.get(r["agency_key"], [])[:3]
            with_admin += bool(ppl)
            row += [x for p in ppl for x in p]
        ws.append(row)
    for col, w in zip("ABCDEFGHIJKL", (5, 44, 36, 18, 24, 34, 26, 18, 26, 18, 26, 18)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{'L' if admins else 'F'}{len(rows) + 1}"
    if admins:
        out = CFG.data_dir / "files" / "my_groups_admins.xlsx"
        out.parent.mkdir(parents=True, exist_ok=True)
        wb.save(out)
        return out, len(rows), with_admin
    out = CFG.data_dir / "files" / "my_groups.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out, len(rows)


def samana() -> bool:
    return settings().get("mode") == "samana"


def switch_to_samana() -> dict:
    """Аида перешла в Samana. Очередь та же, но текст — «давай сделаю группу Samana - <агентство>»;
    агентства, снятые как «уже в группе OBG», возвращаются в очередь первыми; присланные, но не
    отправленные карточки получают новый текст. Уже отправленное не трогаем."""
    _ensure()
    set_settings(mode="samana")
    with db.conn() as c:
        joined = [dict(r) for r in c.execute("SELECT * FROM rg_targets WHERE status='joined'")]
        cards = [r["agency_key"] for r in c.execute("SELECT agency_key FROM rg_targets WHERE status='card'")]
    back = 0
    for t in joined:
        cands = candidates(t["agency_key"], json.loads(t.get("tried") or "[]"))
        if not cands:
            continue
        update(t["agency_key"], status="todo", tg_message_id=None, text=None, card_at=None, phone=cands[0]["phone"],
               reason="тёплый контакт: ты состоишь в их группе OBG; " + _reason(cands[0]))
        back += 1
    for k in cards:
        update(k, text=write_text(get(k)))
    db.kv_set("regroup_done_noted", None)
    return {"returned": back, "rewritten": len(cards)}


def switch_to_obg() -> dict:
    """Обратно к задаче «вернуться в группы OBG»: текст «Это Аида с OBG… добавь мой новый номер»,
    агентства, где она уже состоит в группе, снимаются с очереди, их карточки гаснут."""
    _ensure()
    set_settings(mode="obg")
    with db.conn() as c:
        cards = [r["agency_key"] for r in c.execute("SELECT agency_key FROM rg_targets WHERE status='card'")]
    for k in cards:
        update(k, text=write_text(get(k)))
    skipped = apply_joined()
    return {"rewritten": len(cards), "skipped": skipped}


def set_settings(**kw) -> dict:
    s = {**settings(), **{k: v for k, v in kw.items() if v not in (None, "")}}
    db.kv_set("regroup_settings", s)
    return s


def person(phone: str) -> dict:
    with db.conn() as c:
        r = c.execute("SELECT * FROM rg_people WHERE phone=?", (phone,)).fetchone()
    return dict(r) if r else {"phone": phone, "name": "", "groups": "[]", "role": "", "agency": ""}


def get(key: str) -> dict | None:
    _ensure()
    with db.conn() as c:
        r = c.execute("SELECT * FROM rg_targets WHERE agency_key=?", (key,)).fetchone()
    return dict(r) if r else None


def _target_by_phone(phone: str) -> dict | None:
    with db.conn() as c:
        r = c.execute("SELECT * FROM rg_targets WHERE phone=? ORDER BY card_at DESC", (phone,)).fetchone()
    return dict(r) if r else None


def pretty_phone(ph: str) -> str:
    d = re.sub(r"\D", "", ph or "")
    if len(d) == 12 and d.startswith("971"):
        return f"+971 {d[3:5]} {d[5:8]} {d[8:]}"
    return ("+" + d) if d else ""


def new_phone() -> str:
    """Новый номер Аиды для текста: из настроек, иначе номер основного моста (.env, в коде его нет)."""
    return pretty_phone(settings().get("new_phone") or os.environ.get("FU_WA_PHONE", ""))


def _cyr_share(s: str) -> float:
    letters = [ch for ch in s if ch.isalpha()]
    return sum("а" <= ch.lower() <= "я" or ch in "ёЁ" for ch in letters) / len(letters) if letters else 0.0


def text_lang(t: dict, p: dict) -> str:
    lang = (settings().get("lang") or "").lower()
    if lang[:2] in ("ru", "ру"):
        return "ru"
    if lang[:2] in ("en", "ан"):
        return "en"
    if _cyr_share(p.get("name") or "") > 0.5:
        return "ru"
    try:
        from . import wa_live
        ch = wa_live.to_chat(t["phone"])
        return "ru" if ch and _cyr_share(ch.render(limit_chars=1500)) > 0.5 else "en"
    except Exception:
        return "en"


_ROLE_WORDS = {"agent", "admin", "broker", "агент", "админ", "брокер", "mr", "mrs", "ms"}


def first_name(full: str) -> str:
    for w in re.split(r"[\s,/|()\-]+", full or ""):
        if w.isalpha() and len(w) > 1 and w.lower() not in _ROLE_WORDS:
            return w[:1].upper() + w[1:]
    return ""


THANKS = {"ru": ["Заранее спасибо большое!", "Заранее благодарю!"],
          "en": ["Thanks a lot in advance!", "Thank you so much in advance!"]}


def write_text(t: dict) -> str:
    """Текст по образцу Аиды: тёплый, «Аида с OBG», новый номер, группа «OBG - <агентство>»."""
    p = person(t["phone"])
    lang = text_lang(t, p)
    name = first_name(p.get("name") or "")
    num = new_phone()
    thanks = THANKS[lang][sum(map(ord, t["agency_key"])) % 2]
    if samana():  # Аида перешла в Samana: не просимся в группы OBG, а предлагаем свою группу Samana
        if lang == "ru":
            return (f"Привет{', ' + name if name else ''}, как дела? Это Аида. Я перешла из OBG в Samana. "
                    f"Давай сделаю группу Samana - {t['agency']} и буду присылать туда наличие и условия? "
                    f"{'Мой новый номер ' + num + '.' if num else ''}".strip())
        return (f"Hi{' ' + name if name else ''}, how are you? This is Aida. I have moved from OBG to Samana. "
                f"Shall I create a group Samana - {t['agency']} and share availability and offers there? "
                f"{'My new number is ' + num + '.' if num else ''}".strip())
    if lang == "ru":
        return (f"Привет{', ' + name if name else ''}, как дела? Это Аида с OBG. У меня старый WhatsApp забанили, "
                f"и я выпала из всех групп. Поэтому могу попросить тебя добавить мой новый номер{' ' + num if num else ''} "
                f"в нашу группу OBG - {t['agency']}? {thanks}")
    return (f"Hi{' ' + name if name else ''}, how are you? This is Aida from OBG. My old WhatsApp got banned "
            f"and I dropped out of all the groups. Could I ask you to add my new number{' ' + num if num else ''} "
            f"to our group OBG - {t['agency']}? {thanks}")


def _fmt_phone(ph: str) -> str:
    return "+" + ph


def card(t: dict) -> tuple[str, list]:
    p = person(t["phone"])
    role = "админ группы" if p.get("role") == "admin" else "агент"
    what = "группа Samana" if samana() else "вернуть в группы"
    head = (f"👥 <b>{tg.esc(t['agency'])}</b> — {what}\n"
            f"Кому: <b>{tg.esc(p.get('name') or '')}</b> ({role})\n"
            f"📞 Позвонить: {tg.esc(_fmt_phone(t['phone']))}  ← нажми на номер\n"
            f"<i>Почему он: {tg.esc(t.get('reason') or '')}</i>\n\n"
            f"✍️ Текст (нажми — скопируется):\n{tg.copy_block(t.get('text') or '')}")
    st = t["status"]
    if st == "joined":
        return (f"👥 <b>{tg.esc(t['agency'])}</b>\n✅ Ты {tg.esc(t.get('reason') or 'уже в группе')} — писать не нужно."), []
    k = t["agency_key"]
    fail_btn = {"text": "🚫 Не получилось вернуть", "callback_data": f"g:fail:{k}"[:64]}
    if st == "failed":
        return head + f"\n\n🚫 Не получилось вернуть: {tg.esc(t.get('note') or 'причина не указана')}", \
            [[{"text": "↩️ Вернуть в работу", "callback_data": f"g:no:{k}"[:64]}]]
    if st == "failing":  # выбор причины
        return head + "\n\n🚫 <b>Почему не получилось?</b>", \
            [[{"text": label, "callback_data": f"g:{code}:{k}"[:64]}] for code, label in FAIL.items()] \
            + [[{"text": "✍️ Другая причина", "callback_data": f"g:fother:{k}"[:64]},
                {"text": "Отмена", "callback_data": f"g:no:{k}"[:64]}]]
    if st in ("queued", "sent", "replied", "skipped", "removed"):
        head += {"queued": "\n\n⏳ Отправляется…", "sent": "\n\n✅ Отправлено", "replied": "\n\n💬 Ответил",
                 "skipped": "\n\n⏭ Пропущено", "removed": "\n\n🗑 Агентство убрано"}[st]
        return head, ([[fail_btn]] if st in ("sent", "replied") else [])
    rows = [[{"text": "💬 Написать в WhatsApp", "url": phones.wa_link(t["phone"], t.get("text") or "")}]
            + tg.copy_button(t.get("text") or "")]
    if CFG.wa_send:
        rows.append([{"text": "✅ Отправить", "callback_data": f"g:send:{k}"[:64]}])
    rows.append([{"text": "✔️ Отправила сама", "callback_data": f"g:done:{k}"[:64]},
                 {"text": "👤 Другой человек", "callback_data": f"g:next:{k}"[:64]}])
    rows.append([{"text": "⏭ Пропустить", "callback_data": f"g:skip:{k}"[:64]},
                 {"text": "🗑 Убрать агентство", "callback_data": f"g:del:{k}"[:64]}])
    rows.append([fail_btn])
    return head, rows


def _key_from_cb(k: str) -> str:
    """callback_data обрезается до 64 байт — находим агентство по началу ключа."""
    with db.conn() as c:
        r = c.execute("SELECT agency_key FROM rg_targets WHERE agency_key=? OR agency_key LIKE ? LIMIT 1",
                      (k, k + "%")).fetchone()
    return r["agency_key"] if r else k


def update(key: str, **kw) -> dict:
    with db.conn() as c:
        c.execute(f"UPDATE rg_targets SET {', '.join(x + '=?' for x in kw)} WHERE agency_key=?", (*kw.values(), key))
    t = get(key)
    if t and t.get("tg_message_id"):
        text, btn = card(t)
        tg.edit(t["tg_message_id"], text, btn)
    return t


def next_person(key: str) -> dict | None:
    t = get(key)
    tried = json.loads(t["tried"] or "[]") + [t["phone"]]
    cands = candidates(key, tried)
    if not cands:
        update(key, tried=json.dumps(tried), status="skipped")
        tg.send(f"В агентстве {tg.esc(t['agency'])} больше некого предложить.")
        return None
    best = cands[0]
    with db.conn() as c:
        c.execute("UPDATE rg_targets SET phone=?, reason=?, tried=?, text=NULL WHERE agency_key=?",
                  (best["phone"], _reason(best), json.dumps(tried), key))
    t = get(key)
    update(key, text=write_text(t))
    return get(key)


def post_card(key: str, when: str) -> None:
    t = get(key)
    update(key, text=write_text(t), status="card", card_at=when)
    t = get(key)
    text, btn = card(t)
    msg = tg.send(text, btn)
    with db.conn() as c:
        c.execute("UPDATE rg_targets SET tg_message_id=? WHERE agency_key=?", (msg["message_id"], key))


def tick(now: datetime | None = None) -> str | None:
    """Раз в слот — следующая карточка, если кампания запущена и дневной лимит не выбран."""
    _ensure()
    s = settings()
    if not s.get("active"):
        return None
    now = now or datetime.now(ZoneInfo(CFG.tz))
    if now.hour not in SLOTS or now.weekday() == 6:  # по воскресеньям агентства не отвечают — карточек нет
        return None
    slot = f"{now:%Y-%m-%d}-{now.hour}"
    if db.kv_get("regroup_slot") == slot:
        return None
    db.kv_set("regroup_slot", slot)
    apply_joined()  # не просим вернуть туда, где Аида уже состоит
    with db.conn() as c:
        today = c.execute("SELECT count(*) FROM rg_targets WHERE substr(card_at,1,10)=?", (f"{now:%Y-%m-%d}",)).fetchone()[0]
        # тёплые — первыми
        nxt = c.execute("SELECT agency_key FROM rg_targets WHERE status='todo' "
                        "ORDER BY (reason LIKE 'тёплый%') DESC, rowid LIMIT 1").fetchone()
    if today >= int(s.get("daily", 5)):
        return None
    if not nxt:
        if not db.kv_get("regroup_done_noted"):
            db.kv_set("regroup_done_noted", 1)
            tg.system("regroup: all agencies done")
        return None
    post_card(nxt["agency_key"], f"{now:%Y-%m-%d %H:%M}")
    return nxt["agency_key"]


def queue_send(key: str) -> None:
    from . import wa_live
    t = get(key)
    rec = {"ref": f"cg{t['phone']}", "phone": t["phone"], "text": t["text"],
           "approved_at": int(datetime.now().timestamp())}
    with wa_live.outbox_for(t["phone"]).open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    update(key, status="queued")


def on_sent(ref: str, ok: bool, error: str = "") -> None:
    if not ref.startswith("cg"):
        return
    t = _target_by_phone(ref[2:])
    if not t:
        return
    if ok:
        update(t["agency_key"], status="sent", sent_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
    else:
        update(t["agency_key"], status="card")
        tg.send(f"❌ Не отправилось ({tg.esc(t['agency'])}): {tg.esc(error)[:200]}. "
                "Можно по кнопке «Написать в WhatsApp».")


def on_incoming(phone: str, text: str) -> bool:
    """Ответ того, кому писали про группы, — сразу Аиде. True — номер из кампании."""
    _ensure()
    t = _target_by_phone(phone)
    if not t or t["status"] not in ("sent", "card", "queued"):
        return False
    update(t["agency_key"], status="replied")
    p = person(phone)
    tg.send(f"💬 <b>{tg.esc(p.get('name') or phone)}</b> ({tg.esc(t['agency'])}) ответил про группы:\n"
            f"«{tg.esc(text[:500])}»")
    return True


def stats() -> dict:
    _ensure()
    with db.conn() as c:
        return {r["status"]: r["n"] for r in c.execute("SELECT status, count(*) n FROM rg_targets GROUP BY status")}
