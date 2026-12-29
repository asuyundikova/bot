"""Фото, видео и планировки проектов OBG -> темы группы OBG в Telegram (бот AIDA Groups).

Список — deploy/obg_media.json, его готовит облачная сессия Claude. Фото и видео берутся по открытым ссылкам
сайта OBG Connect. Планировки (PDF) приходят так же, как брошюры (fu/obg_brochures.py): зашифрованный файл
на Диске Аиды либо зашифрованная ссылка на оригинал; прочитать может только сервер. Это канал для файлов,
не для команд. Повторный запуск ничего не дублирует.
"""
from __future__ import annotations

import base64
import hashlib
import json
import time

import requests

from .config import CFG, ROOT
from .obg_brochures import DRIVE, TOPICS, _token, decrypt

MANIFEST = ROOT / "deploy" / "obg_media.json"
STATE = CFG.data_dir / "obg_media.json"
LAST = CFG.data_dir / "obg_media_last.json"
IMG = "https://obgconnect.ae/api/public/img/{id}?w=1600"
VIEW = "https://drive.google.com/file/d/{id}/view"
MAX_UPLOAD = 48 * 1024 * 1024          # бот может загрузить файл до 50 МБ


def _get(url: str) -> bytes:
    r = requests.get(url, timeout=900)
    r.raise_for_status()
    return r.content


def key_of(it: dict) -> str:
    return f"{it['slug']}:{it['kind']}:{it.get('id') or it.get('sha256') or ','.join(it.get('ids') or [])[:80]}"


def run(get=_get, api=None, pause: float = 4) -> dict:
    """Возвращает {'sent': n, 'skipped': n, 'failed': {ключ: причина}}."""
    items = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else []
    topics = json.loads(TOPICS.read_text(encoding="utf-8")) if TOPICS.exists() else {}
    done = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else []
    chat, threads = topics.get("chat_id"), topics.get("topics") or {}
    out = {"sent": 0, "skipped": 0, "failed": {}}
    if not items or not chat:
        out["failed"]["*"] = "нет списка" if not items else "группа OBG с темами ещё не создана ботом"
        return out
    tok = _token()

    def tg_api(method: str, data: dict, files: dict | None = None) -> dict:
        return requests.post(f"https://api.telegram.org/bot{tok}/{method}", data=data, files=files, timeout=900).json()
    api = api or tg_api
    for it in items:
        k = key_of(it)
        if k in done:
            out["skipped"] += 1
            continue
        thread = threads.get(it["slug"])
        if not thread:
            out["failed"][k] = "нет темы"
            continue
        base = {"chat_id": chat, "message_thread_id": thread}
        try:
            if it["kind"] == "photos":
                pics = [get(IMG.format(id=i)) for i in it["ids"][:10]]
                if len(pics) == 1:
                    r = api("sendPhoto", {**base, "caption": it.get("caption", "")}, {"photo": ("1.jpg", pics[0])})
                else:
                    media = [{"type": "photo", "media": f"attach://p{n}", **({"caption": it.get("caption", "")} if n == 0 else {})}
                             for n in range(len(pics))]
                    r = api("sendMediaGroup", {**base, "media": json.dumps(media)},
                            {f"p{n}": (f"{n}.jpg", b) for n, b in enumerate(pics)})
            elif it["kind"] == "video":
                if int(it.get("size") or 0) <= MAX_UPLOAD:
                    r = api("sendVideo", {**base, "caption": it["title"], "supports_streaming": "true"},
                            {"video": (it["title"] + ".mp4", get(DRIVE.format(id=it["id"])), "video/mp4")})
                else:       # большой файл бот загрузить не может — даём ссылку
                    r = api("sendMessage", {**base, "text": f"🎬 {it['title']}\n{VIEW.format(id=it['id'])}"})
            elif it["kind"] == "plan":
                if it.get("parts"):
                    pdf = decrypt(b"".join(get(DRIVE.format(id=i)) for i in it["parts"]), it["key"])
                else:
                    pdf = get(decrypt(base64.b64decode(it["src"]), it["key"]).decode())
                if hashlib.sha256(pdf).hexdigest() != it["sha256"] or not pdf.startswith(b"%PDF"):
                    raise ValueError("файл повреждён")
                r = api("sendDocument", {**base, "caption": it.get("caption", "Floor plans")},
                        {"document": (it["name"], pdf, "application/pdf")})
            else:
                raise ValueError("неизвестный вид")
            if not r.get("ok"):
                raise RuntimeError(str(r.get("description"))[:120])
            done.append(k)
            STATE.write_text(json.dumps(done), encoding="utf-8")
            out["sent"] += 1
            time.sleep(pause)
        except Exception as ex:
            out["failed"][k] = str(ex)[:120] or type(ex).__name__
    LAST.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out
