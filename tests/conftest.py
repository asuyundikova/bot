import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def tmp_cfg(tmp_path, monkeypatch):
    from fu import config, store
    monkeypatch.setattr(config.CFG, "data_dir", tmp_path / "data")
    monkeypatch.setattr(config.CFG, "contacts_sheet_id", "")
    monkeypatch.setattr(config.CFG, "leads_sheet_id", "")
    monkeypatch.setattr(config.CFG, "tg_owner_id", 1)
    monkeypatch.setattr(store, "_store", None)
    config.CFG.ensure_dirs()
    return config.CFG
