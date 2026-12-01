"""Материалы застройщика из SharePoint по гостевой ссылке: доступ, поиск проекта, выбор файлов, отправка."""
import pytest

from fu import llm, materials, tg

SITE = "https://dev.sharepoint.com/sites/Mkt"
ROOT = "/sites/Mkt/Shared Documents/Projects"


class Resp:
    def __init__(self, url="", status=200, js=None, content=b""):
        self.url, self.status_code, self._js, self.content = url, status, js or {}, content

    def json(self):
        return self._js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def iter_content(self, n):
        yield self.content


FOLDERS = {ROOT: ["Maserati Island by Samana Collecta", "Samana Ocean Pearl"],
           ROOT + "/Maserati Island by Samana Collecta": ["Images"],
           ROOT + "/Maserati Island by Samana Collecta/Images": [], ROOT + "/Samana Ocean Pearl": []}
FILES = {ROOT + "/Maserati Island by Samana Collecta": [("Maserati Island Brochure.pdf", 9_000_000),
                                                         ("Floor Plans 1BR-3BR.pdf", 2_000_000),
                                                         ("Payment Plan.pdf", 300_000)],
         ROOT + "/Maserati Island by Samana Collecta/Images": [("pool.jpg", 900_000), ("tiny.png", 10_000)]}


class FakeSession:
    def __init__(self, login=False):
        self.headers, self.login = {}, login

    def get(self, url, **kw):
        if "/:f:/" in url:
            if self.login:
                return Resp("https://login.microsoftonline.com/common/oauth2", 200)
            return Resp(f"{SITE}/Shared%20Documents/Forms/AllItems.aspx?id=%2Fsites%2FMkt%2FShared%20Documents%2FProjects")
        if "$value" in url:
            return Resp(content=b"%PDF-1.4 fake")
        folder = url.split("('")[1].split("')")[0].replace("%20", " ").replace("''", "'")
        if url.split("')/")[1].startswith("Files"):
            return Resp(js={"value": [{"Name": n, "ServerRelativeUrl": f"{folder}/{n}", "Length": sz}
                                      for n, sz in FILES.get(folder, [])]})
        return Resp(js={"value": [{"Name": n, "ServerRelativeUrl": f"{folder}/{n}"} for n in FOLDERS.get(folder, [])]})


@pytest.fixture
def env(tmp_cfg, monkeypatch):
    sent = []
    monkeypatch.setattr(tg, "send", lambda text, buttons=None, **kw: sent.append(("msg", text)) or {"message_id": 1})
    monkeypatch.setattr(tg, "send_file", lambda p, caption="": sent.append(("file", caption)))
    monkeypatch.setattr(tg, "send_photos", lambda ps, caption="": sent.append(("photos", len(ps))))
    monkeypatch.setattr(materials.requests, "Session", lambda: FakeSession())
    monkeypatch.setattr(llm, "ask_json", lambda p, s, **k: {"for_aida": "Вилла-резиденции у воды", "facts_missing": [],
                                                           "client_text": "Maserati Island: branded waterfront living."})
    materials.set_link("https://dev.sharepoint.com/:f:/s/Mkt/AbCdEf?e=x")
    return sent


def test_login_only_link_is_reported(tmp_cfg, monkeypatch):
    monkeypatch.setattr(materials.requests, "Session", lambda: FakeSession(login=True))
    with pytest.raises(materials.MaterialsError, match="Anyone with the link"):
        materials.connect("https://dev.sharepoint.com/:f:/s/Mkt/AbCdEf?e=x")


def test_index_find_and_pick(env):
    idx = materials.build_index()
    assert len(idx["folders"]) == 4
    folder, files = materials.find_project("maserati island")
    assert folder.endswith("Maserati Island by Samana Collecta") and len(files) == 5  # с подпапкой Images
    p = materials.pick(files)
    assert p["brochure"][0]["name"] == "Maserati Island Brochure.pdf"
    assert [f["name"] for f in p["layouts"]] == ["Floor Plans 1BR-3BR.pdf"]
    assert [f["name"] for f in p["prices"]] == ["Payment Plan.pdf"]
    assert [f["name"] for f in p["images"]] == ["pool.jpg"]  # крошечные картинки отсеяны
    with pytest.raises(materials.MaterialsError, match="не нашла проект"):
        materials.find_project("Burj Khalifa")


def test_project_pack_sends_everything(env):
    res = materials.project_pack("Maserati Island")
    kinds = [k for k, _ in env]
    assert ("photos", 1) in env and kinds.count("file") == 3
    assert any("Вилла-резиденции" in t for k, t in env if k == "msg")
    assert any("<code>Maserati Island: branded" in t for k, t in env if k == "msg")
    assert res.startswith("Материалы по Maserati Island")
