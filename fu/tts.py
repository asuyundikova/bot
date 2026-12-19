"""Текст -> голосовое сообщение Telegram. Голос синтезатора espeak-ng (роботизированный), перекодировка — через av.
Если синтезатора на сервере нет — возвращаем None, и урок уходит только текстом."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .config import CFG


def available() -> bool:
    return bool(shutil.which("espeak-ng"))


def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[*_#`•→]+", " ", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _to_ogg(wav: Path, ogg: Path) -> None:
    import av
    with av.open(str(wav)) as src, av.open(str(ogg), "w", format="ogg") as dst:
        out = dst.add_stream("libopus", rate=48000)
        out.bit_rate = 24000
        res = av.AudioResampler(format="s16", layout="mono", rate=48000)
        for frame in src.decode(audio=0):
            for f in res.resample(frame):
                for p in out.encode(f):
                    dst.mux(p)
        for f in res.resample(None):
            for p in out.encode(f):
                dst.mux(p)
        for p in out.encode(None):
            dst.mux(p)


def synth(text: str, name: str = "lesson", lang: str = "ru") -> Path | None:
    if not available():
        return None
    d = CFG.data_dir / "voice"
    d.mkdir(parents=True, exist_ok=True)
    txt, wav, ogg = d / f"{name}.txt", d / f"{name}.wav", d / f"{name}.ogg"
    txt.write_text(clean(text), encoding="utf-8")
    try:
        subprocess.run(["espeak-ng", "-v", lang, "-s", "150", "-f", str(txt), "-w", str(wav)],
                       check=True, timeout=300, capture_output=True)
        _to_ogg(wav, ogg)
        return ogg
    except Exception:
        return None
    finally:
        txt.unlink(missing_ok=True)
        wav.unlink(missing_ok=True)
