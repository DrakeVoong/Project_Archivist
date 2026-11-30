import pytest

import archivist.config.settings as settings_mod
from archivist.config.settings import resolve_path


def test_resolve_path_valid(monkeypatch, tmp_path):
    monkeypatch.setattr(settings_mod, "PROJECT_ROOT", tmp_path)
    config_file = tmp_path / "data" / "config.json"
    config_file.parent.mkdir()
    config_file.write_text("{}", encoding="utf-8")

    assert resolve_path("data/config.json") == config_file.resolve()
    assert resolve_path(".") == tmp_path.resolve()


def test_resolve_path_blocks_escape(monkeypatch, tmp_path):
    monkeypatch.setattr(settings_mod, "PROJECT_ROOT", tmp_path)

    with pytest.raises(ValueError):
        resolve_path("../outside.txt")

    with pytest.raises(ValueError):
        resolve_path("data/../../outside.txt")

    with pytest.raises(ValueError):
        resolve_path("C:\\Windows\\win.ini")

    with pytest.raises(ValueError):
        resolve_path("\\\\server\\share\\file.txt")
