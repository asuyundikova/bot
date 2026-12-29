import base64
import hashlib
import json

from fu import obg_brochures as ob
from fu import obg_media as om
from fu import sealed


def test_media_goes_to_topics_once(tmp_cfg, tmp_path, monkeypatch):
    key = tmp_path / "k.pem"
    pub = sealed.public_pem(key)
    monkeypatch.setattr(sealed, "KEY", key)
    pdf = b"%PDF-1.7 plans"
    blob, k1 = ob.encrypt(pdf, pub)
    src, k2 = ob.encrypt(b"https://files.example/plan.pdf", pub)
    sha = hashlib.sha256(pdf).hexdigest()
    man = tmp_path / "m.json"
    man.write_text(json.dumps([
        {"slug": "alpha", "kind": "photos", "ids": ["i1", "i2"], "caption": "Alpha"},
        {"slug": "alpha", "kind": "video", "id": "v1", "title": "Teaser", "size": 1000},
        {"slug": "alpha", "kind": "video", "id": "v2", "title": "Big film", "size": 300_000_000},
        {"slug": "alpha", "kind": "plan", "parts": ["P1"], "key": k1, "sha256": sha, "name": "A.pdf"},
        {"slug": "alpha", "kind": "plan", "src": base64.b64encode(src).decode(), "key": k2, "sha256": sha, "name": "B.pdf",
         "id": "b"},
        {"slug": "nope", "kind": "photos", "ids": ["i9"]}]))
    monkeypatch.setattr(om, "MANIFEST", man)
    monkeypatch.setattr(om, "TOPICS", tmp_path / "t.json")
    monkeypatch.setattr(om, "STATE", tmp_path / "s.json")
    monkeypatch.setattr(om, "LAST", tmp_path / "l.json")
    (tmp_path / "t.json").write_text(json.dumps({"chat_id": -100, "topics": {"alpha": 11}}))
    calls, fetched = [], []

    def get(url):
        fetched.append(url)
        return blob if "id=P1" in url else pdf if url == "https://files.example/plan.pdf" else b"bytes"

    def api(method, data, files=None):
        calls.append((method, data, files))
        return {"ok": True}
    r = om.run(get=get, api=api, pause=0)
    assert r["sent"] == 5 and list(r["failed"].values()) == ["нет темы"]
    assert [c[0] for c in calls] == ["sendMediaGroup", "sendVideo", "sendMessage", "sendDocument", "sendDocument"]
    assert all(c[1]["message_thread_id"] == 11 for c in calls)
    assert "drive.google.com/file/d/v2" in calls[2][1]["text"] and not any("id=v2" in u for u in fetched)   # большой — ссылкой
    assert calls[3][2]["document"][1] == pdf and calls[4][2]["document"][1] == pdf
    assert om.run(get=get, api=api, pause=0)["skipped"] == 5 and len(calls) == 5
