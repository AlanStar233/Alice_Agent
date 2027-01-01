from __future__ import annotations

from alice_agent.core.knowledge.manager import chunk_text, cosine_score, sparse_score


def test_chunk_text_overlap_and_boundaries() -> None:
    text = ("第一段内容。退款流程需要审核。\n\n" * 8).strip()
    chunks = chunk_text(text, chunk_size=120, chunk_overlap=20)
    assert len(chunks) >= 2
    assert all(len(item) <= 120 for item in chunks)
    assert any("退款流程" in item for item in chunks)


def test_sparse_and_cosine_scoring() -> None:
    assert sparse_score("退款流程", "这是退款流程说明") > 0.5
    assert sparse_score("不存在的词", "这是退款流程说明") == 0.0
    assert cosine_score([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert cosine_score([1.0, 0.0], [0.0, 1.0]) == 0.0
