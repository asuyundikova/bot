"""Брошюры проектов OBG -> темы группы OBG в Telegram (бот AIDA Groups).

Брошюры готовит облачная сессия Claude: скачивает с OBG Connect под доступом Аиды, сжимает, убирает телефоны.
На сервер они приезжают зашифрованными: файл на Google Диске Аиды — это шифртекст (AES-GCM), ключ к нему
лежит в deploy/obg_brochures.json, запечатанный открытым ключом сервера (как в fu/sealed.py). Прочитать
может только сервер. Это канал для файлов, не для команд: сервер только расшифровывает PDF и кладёт его
в тему своего проекта. Повторный запуск ничего не дублирует."""
from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path

import requests

from .config import CFG, ROOT

MANIFEST = ROOT / "deploy" / "obg_brochures.json"
TOPICS = CFG.data_dir / "obg_topics.json"
STATE = CFG.data_dir / "obg_brochures.json"
LAST = CFG.data_dir / "obg_brochures_last.json"
DRIVE = "https://drive.usercontent.google.com/download?id={id}&export=download&confirm=t"


def encrypt(pdf: bytes, pub_pem: str) -> tuple[bytes, str]:
    """Для облака: (шифртекст, запечатанный ключ)."""
    import os

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from .sealed import _oaep
    key, nonce = AESGCM.generate_key(256), os.urandom(12)
    blob = nonce + AESGCM(key).encrypt(nonce, pdf, None)
    pub = serialization.load_pem_public_key(pub_pem.encode())
    return blob, base64.b64encode(pub.encrypt(key, _oaep())).decode()


def decrypt(blob: bytes, sealed_key: str, key_path: Path | None = None) -> bytes:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from .sealed import KEY, _oaep
    priv = serialization.load_pem_private_key((key_path or KEY).read_bytes(), password=None)
    key = priv.decrypt(base64.b64decode(sealed_key), _oaep())
    return AESGCM(key).decrypt(blob[:12], blob[12:], None)


def _token() -> str:
    env = ROOT / ".env"
    for line in env.read_text(encoding="utf-8").splitlines() if env.exists() else []:
        if line.startswith("FU_SAMANA_BOT_TOKEN="):
            return line.split("=", 1)[1].strip()
    return ""


def _download(file_id: str) -> bytes:
    r = requests.get(DRIVE.format(id=file_id), timeout=600)
    r.raise_for_status()
    return r.content


def run(download=_download, post=None, pause: float = 4) -> dict:
    """Разложить брошюры по темам. Возвращает {'sent': n, 'skipped': n, 'failed': {slug: причина}}."""
    items = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else []
    topics = json.loads(TOPICS.read_text(encoding="utf-8")) if TOPICS.exists() else {}
    done = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    chat, threads = topics.get("chat_id"), topics.get("topics") or {}
    out = {"sent": 0, "skipped": 0, "failed": {}}
    if not items or not chat:
        out["failed"]["*"] = "нет списка брошюр" if not items else "группа OBG с темами ещё не создана ботом"
        return out
    tok = _token()

    def tg_post(thread: int, name: str, pdf: bytes, caption: str) -> dict:
        r = requests.post(f"https://api.telegram.org/bot{tok}/sendDocument",
                          data={"chat_id": chat, "message_thread_id": thread, "caption": caption},
                          files={"document": (name, pdf, "application/pdf")}, timeout=600)
        return r.json()
    post = post or tg_post
    for it in items:
        slug = it["slug"]
        if done.get(slug) == it["sha256"]:
            out["skipped"] += 1
            continue
        if slug not in threads:
            out["failed"][slug] = "нет темы"
            continue
        try:
            blob = b"".join(download(i) for i in (it.get("parts") or [it["file_id"]]))   # Диск принимает части до 7 МБ
            pdf = decrypt(blob, it["key"])
            if hashlib.sha256(pdf).hexdigest() != it["sha256"] or not pdf.startswith(b"%PDF"):
                raise ValueError("файл повреждён")
            r = post(threads[slug], it["name"], pdf, it.get("caption", "Brochure"))
            if not r.get("ok"):
                raise RuntimeError(str(r.get("description"))[:120])
            done[slug] = it["sha256"]
            STATE.write_text(json.dumps(done), encoding="utf-8")
            out["sent"] += 1
            time.sleep(pause)
        except Exception as ex:
            out["failed"][slug] = str(ex)[:120] or type(ex).__name__
    LAST.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")     # для отчёта о состоянии
    return out
