"""Зашифрованная передача секрета на сервер через (публичный) репозиторий.

Сервер держит закрытый ключ в secrets/inbox_key.pem и публикует открытый в отчёте (ветка vps-status).
В deploy/sealed.txt лежат строки «<id> <base64 RSA-OAEP>»; расшифровать их может только сервер.
Принимаются только настройки из ALLOWED — это не канал для произвольных команд или конфигурации.
"""
from __future__ import annotations

import base64
import re
from pathlib import Path

from .config import ROOT

ALLOWED = {"FU_TG_LEADS_TOKEN": re.compile(r"\d{8,11}:[A-Za-z0-9_-]{35}"),
           "FU_WA_PHONE": re.compile(r"\d{8,15}"), "FU_WA_PHONE2": re.compile(r"\d{8,15}"),
           "FU_CARD_PHONE": re.compile(r"\d{8,15}"),      # номер Аиды для текста просьбы в карточках групп
           "FU_SAMANA_BOT_TOKEN": re.compile(r"\d{8,11}:[A-Za-z0-9_-]{35}")}
KEY = ROOT / "secrets" / "inbox_key.pem"
SEALED = ROOT / "deploy" / "sealed.txt"


def _oaep():
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    return padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None)


def public_pem(key_path: Path = KEY) -> str:
    """Открытый ключ сервера (создаёт пару при первом вызове)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    if key_path.exists():
        priv = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    else:
        priv = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        key_path.parent.mkdir(parents=True, exist_ok=True)
        key_path.write_bytes(priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                serialization.NoEncryption()))
        key_path.chmod(0o600)
    return priv.public_key().public_bytes(serialization.Encoding.PEM,
                                          serialization.PublicFormat.SubjectPublicKeyInfo).decode()


def seal(pub_pem: str, plaintext: str) -> str:
    from cryptography.hazmat.primitives import serialization
    pub = serialization.load_pem_public_key(pub_pem.encode())
    return base64.b64encode(pub.encrypt(plaintext.encode(), _oaep())).decode()


def unseal_all(sealed: Path = SEALED, key_path: Path = KEY, env: Path | None = None) -> list[str]:
    """Расшифровать новые строки и вписать разрешённые настройки в .env. Возвращает имена изменённых настроек."""
    from cryptography.hazmat.primitives import serialization

    from . import db
    env = env or ROOT / ".env"
    if not sealed.exists() or not key_path.exists():
        return []
    priv = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    done = set(db.kv_get("sealed_done", []) or [])
    changed = []
    for line in sealed.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) != 2 or line.startswith("#") or parts[0] in done:
            continue
        sid, blob = parts
        done.add(sid)
        try:
            name, value = priv.decrypt(base64.b64decode(blob), _oaep()).decode().split("=", 1)
        except Exception:
            continue  # зашифровано не нашим ключом или повреждено
        if name not in ALLOWED or not ALLOWED[name].fullmatch(value):
            continue
        lines = [l for l in (env.read_text(encoding="utf-8").splitlines() if env.exists() else [])
                 if not l.startswith(name + "=")]
        env.write_text("\n".join(lines + [f"{name}={value}"]) + "\n", encoding="utf-8")
        env.chmod(0o600)
        changed.append(name)
    db.kv_set("sealed_done", sorted(done))
    return changed
