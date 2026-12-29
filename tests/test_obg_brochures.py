import hashlib
import json

from fu import obg_brochures as ob
from fu import sealed


def test_encrypted_brochure_goes_to_its_topic_once(tmp_cfg, tmp_path, monkeypatch):
    key = tmp_path / "k.pem"
    pub = sealed.public_pem(key)
    monkeypatch.setattr(sealed, "KEY", key)
    pdf = b"%PDF-1.7 brochure body"
    blob, k = ob.encrypt(pdf, pub)
    assert pdf not in blob
    man = tmp_path / "m.json"
    man.write_text(json.dumps([
        {"slug": "alpha", "parts": ["A1", "A2"], "key": k, "sha256": hashlib.sha256(pdf).hexdigest(), "name": "Alpha.pdf"},
        {"slug": "beta", "file_id": "B", "key": k, "sha256": "0" * 64, "name": "Beta.pdf"},
        {"slug": "gamma", "file_id": "A", "key": k, "sha256": hashlib.sha256(pdf).hexdigest(), "name": "G.pdf"}]))
    monkeypatch.setattr(ob, "MANIFEST", man)
    monkeypatch.setattr(ob, "TOPICS", tmp_path / "t.json")
    monkeypatch.setattr(ob, "STATE", tmp_path / "s.json")
    monkeypatch.setattr(ob, "LAST", tmp_path / "l.json")
    (tmp_path / "t.json").write_text(json.dumps({"chat_id": -100, "topics": {"alpha": 11, "beta": 12}}))
    posted = []

    def post(thread, name, data, caption):
        posted.append((thread, name, data))
        return {"ok": True}
    half = len(blob) // 2
    dl = lambda fid: {"A1": blob[:half], "A2": blob[half:]}.get(fid, blob)   # noqa: E731
    r = ob.run(download=dl, post=post, pause=0)
    assert r["sent"] == 1 and posted == [(11, "Alpha.pdf", pdf)]
    assert r["failed"] == {"beta": "файл повреждён", "gamma": "нет темы"}     # чужой или битый файл в группу не уходит
    r = ob.run(download=lambda fid: blob, post=post, pause=0)
    assert r["sent"] == 0 and r["skipped"] == 1 and len(posted) == 1          # повтор не дублирует
