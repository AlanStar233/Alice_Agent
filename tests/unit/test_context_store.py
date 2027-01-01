from __future__ import annotations

from pathlib import Path

import pytest

from alice_agent.core.agent.context_store import (
    ContextFileStore,
    load_managed_context_files,
    validate_context_file_name,
)


def test_validate_context_file_name() -> None:
    assert validate_context_file_name("AGENTS.md") == "AGENTS.md"
    assert validate_context_file_name("SOUL.md") == "SOUL.md"
    assert validate_context_file_name(" 团队规则.md ") == "团队规则.md"
    for bad in ["", "AGENTS", "../AGENTS.md", "a/b.md", "a\\b.md", ".md", "x.txt"]:
        with pytest.raises(ValueError):
            validate_context_file_name(bad)


def test_context_file_store_crud_and_priority(tmp_path: Path) -> None:
    store = ContextFileStore(tmp_path)
    store.write("AGENTS.md", "# 规范\n内容")
    store.write("SOUL.md", "# 人格\n设定")
    store.write("CUSTOM.md", "# 自定义")

    names = [f["name"] for f in store.list_files()]
    assert names == ["SOUL.md", "AGENTS.md", "CUSTOM.md"]
    assert store.read("AGENTS.md")["content"] == "# 规范\n内容"

    loaded = load_managed_context_files(tmp_path)
    assert [e["name"] for e in loaded] == ["SOUL.md", "AGENTS.md", "CUSTOM.md"]
    assert loaded[0]["content"] == "# 人格\n设定"

    store.write("SOUL.md", "更新后")
    assert store.read("SOUL.md")["content"] == "更新后"

    store.delete("CUSTOM.md")
    assert [f["name"] for f in store.list_files()] == ["SOUL.md", "AGENTS.md"]
    with pytest.raises(FileNotFoundError):
        store.delete("CUSTOM.md")
    with pytest.raises(ValueError):
        store.write("../evil.md", "x")
