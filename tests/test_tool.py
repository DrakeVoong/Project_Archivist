import pytest

import archivist.config.settings as settings_mod
import archivist.core.tool as tool_mod


def test_tool_requires_docstring(monkeypatch):
    monkeypatch.setattr(tool_mod, "TOOLS", {})

    with pytest.raises(ValueError):
        @tool_mod.tool
        def no_doc(x: int) -> int:
            return x


def test_tool_requires_type_hints(monkeypatch):
    monkeypatch.setattr(tool_mod, "TOOLS", {})

    with pytest.raises(ValueError):
        @tool_mod.tool
        def no_hint(x) -> str:
            """Missing type hint."""
            return str(x)


def test_tool_schema(monkeypatch):
    monkeypatch.setattr(tool_mod, "TOOLS", {})

    @tool_mod.tool
    def greet(name: str, times: int = 1) -> str:
        """Greet someone."""
        return name * times

    schemas = tool_mod.get_tools()
    assert len(schemas) == 1

    fn = schemas[0]["function"]
    assert fn["name"] == "greet"
    assert fn["parameters"]["required"] == ["name"]
    assert fn["parameters"]["properties"] == {
        "name": {"type": "string"},
        "times": {"type": "integer"},
    }


def test_call_tool_unknown_and_error(monkeypatch, tmp_path):
    monkeypatch.setattr(settings_mod, "PROJECT_ROOT", tmp_path)
    (tmp_path / "subdir").mkdir()

    assert tool_mod.call_tool("missing_tool", {}) == "Unknown tool: missing_tool"

    result = tool_mod.call_tool("read_file", {"relative_path": "subdir"})
    assert result.startswith("Error:")


def test_read_file_and_ls(monkeypatch, tmp_path):
    monkeypatch.setattr(settings_mod, "PROJECT_ROOT", tmp_path)
    (tmp_path / "notes.txt").write_text("hello world", encoding="utf-8")
    (tmp_path / "a.txt").write_text("", encoding="utf-8")

    assert tool_mod.read_file("notes.txt") == "hello world"
    assert tool_mod.read_file("notes.txt", offset=6) == "world"
    assert tool_mod.ls(".") == ["a.txt", "notes.txt"]
