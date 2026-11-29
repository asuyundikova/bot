"""Разбор экспорта чатов WhatsApp / WhatsApp Business (iPhone .zip с _chat.txt, Android .txt)."""
from __future__ import annotations

import re
import unicodedata
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import phones

_LINE = re.compile(
    r"^[‎‏﻿]*\[?"
    r"(?P<date>\d{1,4}[./-]\d{1,2}[./-]\d{1,4}),?[\s  ]+"
    r"(?P<time>\d{1,2}[:.]\d{2}(?:[:.]\d{2})?)"
    r"(?:[\s  ]*(?P<ampm>[AaPp]\.?\s?[Mm]\.?))?"
    r"\]?[\s  ]*(?:[-–][\s  ]+)?"
    r"(?P<rest>.*)$"
)
_TITLE_PATTERNS = [
    re.compile(r"WhatsApp Chat (?:with|-)\s*(.+)$", re.I),
    re.compile(r"Чат WhatsApp с\s*(.+)$", re.I),
    re.compile(r"WhatsApp-чат с\s*(.+)$", re.I),
]
_MEDIA_MARKERS = ("<attached:", "<Media omitted>", "<Без медиафайлов>", "<медиа отсутствует>", "image omitted",
                  "изображение отсутствует", "document omitted", "документ отсутствует")


@dataclass
class Msg:
    dt: datetime
    sender: str
    text: str
    mine: bool = False


@dataclass
class Chat:
    title: str
    source_file: str
    messages: list[Msg] = field(default_factory=list)
    phone: str = ""

    @property
    def senders(self) -> Counter:
        return Counter(m.sender for m in self.messages)

    @property
    def key(self) -> str:
        if self.phone:
            return self.phone
        slug = unicodedata.normalize("NFKC", self.title).strip().lower()
        slug = re.sub(r"[^\w]+", "_", slug, flags=re.U).strip("_")
        return slug or "chat"

    @property
    def last_dt(self) -> datetime | None:
        return self.messages[-1].dt if self.messages else None

    def counterpart(self) -> str:
        others = [s for s, _ in self.senders.most_common() if not any(m.sender == s and m.mine for m in self.messages)]
        return others[0] if others else self.title

    def render(self, limit_chars: int | None = None) -> str:
        lines = []
        for m in self.messages:
            who = "Я (Аида)" if m.mine else m.sender
            lines.append(f"{m.dt:%Y-%m-%d %H:%M} | {who}: {m.text}")
        text = "\n".join(lines)
        if limit_chars and len(text) > limit_chars:
            text = "…(начало обрезано)…\n" + text[-limit_chars:]
        return text


def _clean(s: str) -> str:
    return s.replace("‎", "").replace("‏", "").replace("﻿", "").strip()


def _detect_day_first(dates: list[str]) -> bool:
    day_first_votes = month_first_votes = 0
    for d in dates:
        parts = re.split(r"[./-]", d)
        if len(parts) != 3 or len(parts[0]) == 4:
            continue
        a, b = int(parts[0]), int(parts[1])
        if a > 12:
            day_first_votes += 1
        elif b > 12:
            month_first_votes += 1
    if month_first_votes > day_first_votes:
        return False
    if day_first_votes:
        return True
    # Без подсказок: точки почти всегда dd.mm, слэши — чаще US (iPhone en-US)
    return "." in (dates[0] if dates else ".")


def _parse_dt(date: str, time: str, ampm: str | None, day_first: bool) -> datetime | None:
    parts = [int(p) for p in re.split(r"[./-]", date)]
    if len(str(re.split(r"[./-]", date)[0])) == 4:
        y, mo, d = parts
    else:
        d, mo, y = parts if day_first else (parts[1], parts[0], parts[2])
    if y < 100:
        y += 2000
    tparts = [int(p) for p in re.split(r"[:.]", time)]
    h, mi = tparts[0], tparts[1]
    s = tparts[2] if len(tparts) > 2 else 0
    if ampm:
        pm = ampm.lower().startswith("p")
        if pm and h < 12:
            h += 12
        if not pm and h == 12:
            h = 0
    try:
        return datetime(y, mo, d, h, mi, s)
    except ValueError:
        return None


def parse_text(text: str, title: str, source_file: str = "", default_cc: str = "971") -> Chat:
    raw_lines = text.splitlines()
    matches = [(_LINE.match(_clean(l) if l.strip() else l), l) for l in raw_lines]
    day_first = _detect_day_first([m.group("date") for m, _ in matches if m])
    chat = Chat(title=title, source_file=source_file)
    current: Msg | None = None
    for m, line in matches:
        if m:
            rest = m.group("rest")
            if ": " not in rest:
                current = None  # системное сообщение ("сообщения защищены шифрованием" и т.п.)
                continue
            sender, body = rest.split(": ", 1)
            dt = _parse_dt(m.group("date"), m.group("time"), m.group("ampm"), day_first)
            if dt is None:
                continue
            body = _clean(body)
            if any(marker.lower() in body.lower() for marker in _MEDIA_MARKERS):
                body = "[вложение]"
            current = Msg(dt=dt, sender=_clean(sender), text=body)
            chat.messages.append(current)
        elif current is not None and line.strip():
            current.text += "\n" + _clean(line)
    # телефон: из названия чата или из имени собеседника, если контакт не сохранён
    chat.phone = phones.normalize(title, default_cc) if re.fullmatch(r"[\d\s+().\-]+", title.strip()) else ""
    if not chat.phone:
        for sender in chat.senders:
            if re.fullmatch(r"[\d\s+().\-‪‬]+", sender):
                chat.phone = phones.normalize(sender, default_cc)
                break
    return chat


def title_from_filename(name: str) -> str:
    stem = Path(name).stem
    for pat in _TITLE_PATTERNS:
        m = pat.search(stem)
        if m:
            return m.group(1).strip()
    return stem


def load_file(path: Path, default_cc: str = "971") -> list[Chat]:
    """Читает .zip (iPhone/Android) или .txt. Возвращает 0..N чатов."""
    chats: list[Chat] = []
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            txts = [n for n in zf.namelist() if n.lower().endswith(".txt") and not n.startswith("__MACOSX")]
            for n in txts:
                data = zf.read(n).decode("utf-8", errors="replace")
                base = Path(n).name
                title = title_from_filename(path.name if base in ("_chat.txt", "chat.txt") or len(txts) == 1 else base)
                chats.append(parse_text(data, title, path.name, default_cc))
    elif path.suffix.lower() == ".txt":
        data = path.read_text(encoding="utf-8", errors="replace")
        chats.append(parse_text(data, title_from_filename(path.name), path.name, default_cc))
    return [c for c in chats if c.messages]


def mark_mine(chats: list[Chat], my_names: list[str]) -> str:
    """Помечает сообщения Аиды. Если имена не заданы — берёт отправителя, который есть в большинстве чатов."""
    names = {n.strip().lower() for n in my_names if n.strip()}
    guessed = ""
    if not names and len(chats) >= 2:
        presence = Counter()
        for c in chats:
            for s in c.senders:
                presence[s] += 1
        top, cnt = presence.most_common(1)[0]
        if cnt >= max(2, int(len(chats) * 0.6)):
            names = {top.lower()}
            guessed = top
    for c in chats:
        for m in c.messages:
            m.mine = m.sender.lower() in names
    return guessed
