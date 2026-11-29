"""Список контактов — источник правды. Google-таблица (или CSV, если таблица не настроена)."""
from __future__ import annotations

import csv
import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .config import CFG

log = logging.getLogger(__name__)

# ключ -> заголовок колонки в таблице (Аида видит русские заголовки)
COLUMNS: dict[str, str] = {
    "key": "ключ",
    "name": "имя",
    "phone": "телефон",
    "role": "кто (client/broker)",
    "lang": "язык",
    "source": "источник",
    "interest": "что запрашивал",
    "area": "район",
    "property_type": "тип",
    "budget": "бюджет",
    "sent": "что отправили",
    "last_topic": "на чём остановились",
    "last_contact": "последний контакт",
    "status": "статус",
    "priority": "приоритет (1-3)",
    "checked": "проверено",
    "no_reply_count": "без ответа подряд",
    "last_followup": "последний follow-up",
    "next_after": "не раньше",
    "notes": "заметки",
    "chat_file": "файл чата",
    "crm_id": "id в CRM",
    "crm_status": "статус в CRM",
    "updated_at": "обновлено",
}
KEYS = list(COLUMNS)
LABEL_TO_KEY = {v: k for k, v in COLUMNS.items()}

STATUSES = ("new", "active", "paused", "do_not_contact", "closed", "excluded")
LOG_COLUMNS = ["когда", "ключ", "имя", "событие", "текст", "новость"]


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


class BaseStore:
    def all(self) -> list[dict]:
        raise NotImplementedError

    def save_rows(self, rows: list[dict]) -> None:
        """Записывает изменённые/новые строки (по полю key)."""
        raise NotImplementedError

    def log(self, key: str, name: str, event: str, text: str = "", news: str = "") -> None:
        raise NotImplementedError

    # --- общие операции ---
    def get(self, key: str) -> dict | None:
        for r in self.all():
            if r.get("key") == key:
                return r
        return None

    def update(self, key: str, **fields) -> dict | None:
        row = self.get(key)
        if row is None:
            return None
        row.update({k: ("" if v is None else str(v)) for k, v in fields.items()})
        row["updated_at"] = now_str()
        self.save_rows([row])
        return row

    def upsert_many(self, incoming: Iterable[dict], overwrite: tuple[str, ...] = ()) -> tuple[int, int]:
        """Новые строки добавляет; у существующих заполняет только пустые поля
        (правки Аиды не затираются), кроме полей из overwrite и last_contact (берётся более поздняя дата)."""
        existing = {r["key"]: r for r in self.all()}
        by_phone = {r["phone"]: r for r in existing.values() if r.get("phone")}
        changed: list[dict] = []
        added = updated = 0
        for inc in incoming:
            inc = {k: ("" if v is None else str(v)) for k, v in inc.items() if k in COLUMNS}
            cur = existing.get(inc.get("key", "")) or (by_phone.get(inc["phone"]) if inc.get("phone") else None)
            if cur is None:
                row = {k: "" for k in KEYS}
                row.update(inc)
                row.setdefault("status", "new")
                row["status"] = row["status"] or "new"
                row["updated_at"] = now_str()
                existing[row["key"]] = row
                if row.get("phone"):
                    by_phone[row["phone"]] = row
                changed.append(row)
                added += 1
                continue
            touched = False
            for k, v in inc.items():
                if k == "key" or not v:
                    continue
                if k == "last_contact":
                    if v > (cur.get(k) or ""):
                        cur[k] = v
                        touched = True
                elif k in overwrite or not cur.get(k):
                    if cur.get(k) != v:
                        cur[k] = v
                        touched = True
            if touched:
                cur["updated_at"] = now_str()
                changed.append(cur)
                updated += 1
        if changed:
            self.save_rows(changed)
        return added, updated


class CsvStore(BaseStore):
    def __init__(self, path: Path):
        self.path = path
        self.log_path = path.with_name("log.csv")

    def all(self) -> list[dict]:
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        return [{k: r.get(COLUMNS[k], "") or "" for k in KEYS} for r in rows]

    def save_rows(self, rows: list[dict]) -> None:
        current = {r["key"]: r for r in self.all()}
        for r in rows:
            current[r["key"]] = {k: r.get(k, "") for k in KEYS}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow([COLUMNS[k] for k in KEYS])
            for r in current.values():
                w.writerow([r.get(k, "") for k in KEYS])

    def log(self, key, name, event, text="", news="") -> None:
        new = not self.log_path.exists()
        with self.log_path.open("a", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(LOG_COLUMNS)
            w.writerow([now_str(), key, name, event, text, news])


class SheetStore(BaseStore):
    """Лист «contacts» и лист «log» в Google-таблице. Кеширует чтение на время одного процесса-шага."""

    def __init__(self, sheet_id: str, sa_json: str):
        import gspread  # ленивый импорт: тесты и CSV-режим без Google-библиотек

        gc = gspread.service_account(filename=sa_json)
        self.sh = gc.open_by_key(sheet_id)
        self.ws = self._worksheet("contacts", [COLUMNS[k] for k in KEYS])
        self.log_ws = self._worksheet("log", LOG_COLUMNS)
        self._cache: list[dict] | None = None
        self._loaded_at = 0.0
        self._lock = threading.RLock()
        self._header: list[str] = []

    def _worksheet(self, title: str, header: list[str]):
        import gspread

        try:
            ws = self.sh.worksheet(title)
        except gspread.WorksheetNotFound:
            ws = self.sh.add_worksheet(title=title, rows=1000, cols=max(len(header), 10))
        first = ws.row_values(1)
        if not first:
            ws.update([header], "A1")
            ws.freeze(rows=1)
        elif title == "contacts":
            missing = [h for h in header if h not in first]
            if missing:  # добавили колонку в новой версии — дописываем справа
                ws.update([first + missing], "A1")
        return ws

    def _load(self) -> list[dict]:
        with self._lock:
            return self._load_unlocked()

    def _load_unlocked(self) -> list[dict]:
        values = self.ws.get_all_values()
        self._header = values[0] if values else []
        rows = []
        for i, line in enumerate(values[1:], start=2):
            rec = {LABEL_TO_KEY.get(h, h): (line[j] if j < len(line) else "") for j, h in enumerate(self._header)}
            row = {k: rec.get(k, "") for k in KEYS}
            if not row["key"]:
                if not any(row.values()):
                    continue
                row["key"] = row["phone"] or f"row{i}"  # строку добавили руками без ключа
            row["_row"] = i
            rows.append(row)
        self._cache = rows
        self._loaded_at = time.time()
        return rows

    def all(self) -> list[dict]:
        # Аида правит таблицу руками — кеш живёт недолго
        fresh = self._cache is not None and time.time() - self._loaded_at < 60
        return [dict(r) for r in (self._cache if fresh else self._load())]

    def refresh(self) -> None:
        self._cache = None

    def save_rows(self, rows: list[dict]) -> None:
        with self._lock:
            self._save_unlocked(rows)

    def _save_unlocked(self, rows: list[dict]) -> None:
        import gspread.utils as gu

        if self._cache is None:
            self._load()
        index = {r["key"]: r for r in self._cache}
        header = self._header
        updates, appends = [], []
        for r in rows:
            line = [r.get(LABEL_TO_KEY.get(h, h), "") for h in header]
            cached = index.get(r["key"])
            if cached and cached.get("_row"):
                rown = cached["_row"]
                end = gu.rowcol_to_a1(rown, len(header))
                updates.append({"range": f"A{rown}:{end}", "values": [line]})
                cached.update({k: r.get(k, "") for k in KEYS})
            else:
                appends.append(line)
        if updates:
            self.ws.batch_update(updates, value_input_option="RAW")
        if appends:
            self.ws.append_rows(appends, value_input_option="RAW")
            self._cache = None  # номера строк поменялись

    def log(self, key, name, event, text="", news="") -> None:
        self.log_ws.append_row([now_str(), key, name, event, text, news], value_input_option="RAW")


_store: BaseStore | None = None


def get_store() -> BaseStore:
    global _store
    if _store is None:
        if CFG.contacts_sheet_id:
            _store = SheetStore(CFG.contacts_sheet_id, CFG.google_sa_json)
        else:
            log.warning("FU_CONTACTS_SHEET_ID не задан — работаю с data/contacts.csv")
            _store = CsvStore(CFG.data_dir / "contacts.csv")
    return _store
