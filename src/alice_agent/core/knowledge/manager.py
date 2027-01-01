"""Knowledge base manager: built-in hybrid RAG + external knowledge providers."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import time
from collections import Counter
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)


class KnowledgeError(ValueError):
    pass


def chunk_text(text: str, chunk_size: int = 500, chunk_overlap: int = 80) -> list[str]:
    """Split text into overlapping chunks preferring paragraph/sentence boundaries."""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return []
    size = max(100, min(int(chunk_size or 500), 4000))
    overlap = max(0, min(int(chunk_overlap or 0), size - 1))
    paragraphs = [part.strip() for part in re.split(r"\n{2,}", raw) if part.strip()]
    units: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= size:
            units.append(paragraph)
            continue
        sentences = [
            item.strip() for item in re.split(r"(?<=[。！？!?；;.\n])", paragraph) if item.strip()
        ]
        current = ""
        for sentence in sentences:
            if len(current) + len(sentence) <= size:
                current += sentence
            else:
                if current:
                    units.append(current.strip())
                    current = ""
                if len(sentence) <= size:
                    current = sentence
                else:
                    for start in range(0, len(sentence), max(1, size - overlap)):
                        piece = sentence[start : start + size].strip()
                        if piece:
                            units.append(piece)
        if current.strip():
            units.append(current.strip())

    chunks: list[str] = []
    buffer = ""
    for unit in units:
        candidate = f"{buffer}\n\n{unit}".strip() if buffer else unit
        if len(candidate) <= size:
            buffer = candidate
            continue
        if buffer:
            chunks.append(buffer)
            tail = buffer[-overlap:] if overlap else ""
            buffer = f"{tail}{unit}".strip() if tail else unit
            if len(buffer) > size:
                chunks.append(buffer[:size].strip())
                buffer = buffer[size - overlap :].strip() if overlap else ""
        else:
            chunks.append(unit[:size].strip())
            buffer = ""
    if buffer:
        chunks.append(buffer[:size].strip())
    # Deduplicate adjacent identical chunks while preserving order.
    result: list[str] = []
    for chunk in chunks:
        clean = chunk.strip()
        if clean and (not result or result[-1] != clean):
            result.append(clean)
    return result


def _sparse_terms(text: str) -> list[str]:
    lowered = str(text or "").lower()
    terms: set[str] = set(re.findall(r"[a-z0-9_]{2,}", lowered))
    for run in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(run) == 1:
            terms.add(run)
        else:
            terms.update(run[i : i + 2] for i in range(len(run) - 1))
    return [term for term in terms if term]


def sparse_score(query: str, content: str) -> float:
    terms = _sparse_terms(query)
    if not terms:
        return 0.0
    haystack = str(content or "").lower()
    if not haystack:
        return 0.0
    counts = Counter()
    for term in terms:
        occurrences = haystack.count(term)
        if occurrences:
            counts[term] = occurrences
    if not counts:
        return 0.0
    coverage = len(counts) / len(terms)
    density = min(1.0, sum(counts.values()) / max(1, len(terms)))
    return round(min(1.0, coverage * 0.8 + min(1.0, density / 5.0) * 0.2), 4)


def cosine_score(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na == 0 or nb == 0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def _dot_get(data: Any, path: str, default: Any = None) -> Any:
    current = data
    for part in str(path or "").split("."):
        if not part:
            continue
        if isinstance(current, dict):
            if part not in current:
                return default
            current = current[part]
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            if index >= len(current):
                return default
            current = current[index]
        else:
            return default
    return current


class KnowledgeManager:
    def __init__(self, config_manager: Any, provider_manager: Any, store: Any) -> None:
        self.config_manager = config_manager
        self.provider_manager = provider_manager
        self.store = store

    def bot_access(self, adapter_id: str | None) -> dict[str, Any]:
        """Resolve knowledge access scope for a bot/adapter instance."""
        clean_id = str(adapter_id or "").strip()
        all_access = {"enabled": True, "mode": "all", "scope": None, "scope_set": None}
        if not clean_id:
            return all_access
        try:
            bot = self.config_manager.get_bot(clean_id, masked=False)
        except Exception:
            bot = None
        if not bot:
            return all_access
        cfg = bot.get("config") or {}
        mode = str(cfg.get("knowledge_mode") or "all").strip().lower()
        if mode not in {"all", "selected", "none"}:
            mode = "all"
        if mode == "none":
            return {"enabled": False, "mode": "none", "scope": [], "scope_set": set()}
        if mode == "selected":
            scope = [
                str(item).strip()
                for item in (cfg.get("knowledge_scope") or [])
                if str(item).strip()
            ]
            return {
                "enabled": bool(scope),
                "mode": "selected",
                "scope": scope,
                "scope_set": set(scope),
            }
        return all_access

    def _cfg(self) -> dict[str, Any]:
        return self.config_manager.get("knowledge", {}) or {}

    def embedding_models(self) -> list[dict[str, Any]]:
        if self.provider_manager is None or not hasattr(self.provider_manager, "models_of_type"):
            return []
        try:
            return self.provider_manager.models_of_type("embedding")
        except Exception:
            return []

    def _resolve_embedding_model(self, explicit: str = "") -> str:
        models = self.embedding_models()
        ids = [str(item.get("id") or "") for item in models if item.get("id")]
        if explicit:
            if explicit in ids:
                return explicit
            raise KnowledgeError(f"Embedding 模型不可用: {explicit}")
        configured = str(self._cfg().get("embedding_model_id") or "").strip()
        if configured:
            if configured in ids:
                return configured
            raise KnowledgeError(f"默认 Embedding 模型不可用: {configured}")
        if not ids:
            raise KnowledgeError(
                "尚未配置可用的 Embedding 模型，请先在「模型与 Provider」中添加并启用 Embedding 模型"
            )
        return ids[0]

    def list_builtin(self) -> list[dict[str, Any]]:
        # Async callers use list_builtin_async; this sync helper is for adapter listing only.
        raise NotImplementedError

    async def list_builtin_async(self) -> list[dict[str, Any]]:
        rows = await self.store.list_knowledge_bases()
        embedding_ids = {str(item.get("id") or "") for item in self.embedding_models()}
        for row in rows:
            model_id = str(row.get("embedding_model_id") or "")
            row["embedding_available"] = (not model_id) or (model_id in embedding_ids)
            if not model_id and embedding_ids:
                row["effective_embedding_model"] = next(iter(embedding_ids))
            else:
                row["effective_embedding_model"] = model_id
        return rows

    async def create_builtin(self, data: dict[str, Any]) -> dict[str, Any]:
        name = str(data.get("name") or "").strip()
        if not name:
            raise KnowledgeError("知识库名称不能为空")
        existing = await self.store.list_knowledge_bases()
        if any(str(item.get("name") or "") == name for item in existing):
            raise KnowledgeError(f"知识库名称已存在: {name}")
        explicit_model = str(data.get("embedding_model_id") or "").strip()
        model_id = self._resolve_embedding_model(explicit_model)
        chunk_size = int(data.get("chunk_size") or 500)
        chunk_overlap = int(data.get("chunk_overlap") or 80)
        if chunk_size < 100 or chunk_size > 4000:
            raise KnowledgeError("chunk_size 必须在 100~4000 之间")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise KnowledgeError("chunk_overlap 必须 >=0 且小于 chunk_size")
        top_k = max(1, min(int(data.get("top_k") or 5), 20))
        threshold = max(0.0, min(float(data.get("score_threshold") or 0.0), 1.0))
        return await self.store.create_knowledge_base(
            {
                "name": name,
                "description": str(data.get("description") or "").strip(),
                "embedding_model_id": model_id,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
                "top_k": top_k,
                "score_threshold": threshold,
            }
        )

    async def update_builtin(self, kb_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        clean: dict[str, Any] = {}
        if "name" in data and data.get("name") is not None:
            name = str(data.get("name") or "").strip()
            if not name:
                raise KnowledgeError("知识库名称不能为空")
            clean["name"] = name
        if "description" in data and data.get("description") is not None:
            clean["description"] = str(data.get("description") or "").strip()
        if "embedding_model_id" in data and data.get("embedding_model_id") is not None:
            clean["embedding_model_id"] = self._resolve_embedding_model(
                str(data.get("embedding_model_id") or "").strip()
            )
        if "chunk_size" in data and data.get("chunk_size") is not None:
            chunk_size = int(data.get("chunk_size"))
            if chunk_size < 100 or chunk_size > 4000:
                raise KnowledgeError("chunk_size 必须在 100~4000 之间")
            clean["chunk_size"] = chunk_size
        if "chunk_overlap" in data and data.get("chunk_overlap") is not None:
            clean["chunk_overlap"] = max(0, int(data.get("chunk_overlap")))
        if "top_k" in data and data.get("top_k") is not None:
            clean["top_k"] = max(1, min(int(data.get("top_k")), 20))
        if "score_threshold" in data and data.get("score_threshold") is not None:
            clean["score_threshold"] = max(0.0, min(float(data.get("score_threshold")), 1.0))
        if clean and "chunk_size" in clean:
            overlap = clean.get("chunk_overlap")
            if overlap is None:
                current = await self.store.get_knowledge_base(kb_id)
                overlap = int((current or {}).get("chunk_overlap") or 0)
            if overlap >= clean["chunk_size"]:
                raise KnowledgeError("chunk_overlap 必须小于 chunk_size")
        return await self.store.update_knowledge_base(kb_id, **clean)

    async def _embed_chunks(self, kb: dict[str, Any], texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model_id = str(kb.get("embedding_model_id") or "").strip() or None
        try:
            return await self.provider_manager.embed_texts(texts, model_id=model_id)
        except Exception as exc:  # noqa: BLE001
            raise KnowledgeError(f"Embedding 失败: {exc}") from exc

    def _build_chunk_payloads(
        self, kb: dict[str, Any], texts: list[str], vectors: list[list[float]]
    ) -> list[dict[str, Any]]:
        payloads: list[dict[str, Any]] = []
        for idx, content in enumerate(texts):
            vector = vectors[idx] if idx < len(vectors) else []
            payloads.append(
                {
                    "content": content,
                    "vector": vector,
                    "token_count": max(1, len(content) // 4),
                    "metadata": {"chunk_size": kb.get("chunk_size")},
                }
            )
        return payloads

    def extract_upload_text(self, filename: str, data: bytes) -> str:
        """Extract plain text from an uploaded file (UTF-8 text or PDF)."""
        is_pdf = filename.lower().endswith(".pdf") or data.startswith(b"%PDF")
        if is_pdf:
            try:
                from pypdf import PdfReader
            except ImportError as exc:  # pragma: no cover - dependency is required
                raise KnowledgeError("缺少 PDF 解析依赖 pypdf，请先安装依赖") from exc
            try:
                reader = PdfReader(io.BytesIO(data))
                if getattr(reader, "is_encrypted", False):
                    try:
                        reader.decrypt("")
                    except Exception as exc:  # noqa: BLE001
                        raise KnowledgeError("PDF 已加密，无法提取文本") from exc
                parts: list[str] = []
                for page in list(reader.pages):
                    try:
                        text = page.extract_text() or ""
                    except Exception:  # noqa: BLE001
                        text = ""
                    if text.strip():
                        parts.append(text.strip())
            except KnowledgeError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise KnowledgeError(f"PDF 解析失败: {exc}") from exc
            result = "\n\n".join(parts).strip()
            if not result:
                raise KnowledgeError(
                    "PDF 未提取到文本（可能是扫描版/图片型 PDF，当前暂不支持 OCR）"
                )
            return result
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise KnowledgeError("不支持的文件格式：仅支持文本文件和 PDF") from exc

    async def add_document(
        self,
        kb_id: str,
        *,
        title: str,
        filename: str = "",
        content: str,
    ) -> dict[str, Any]:
        kb = await self.store.get_knowledge_base(kb_id)
        if kb is None:
            raise KnowledgeError(f"知识库不存在: {kb_id}")
        text = str(content or "").strip()
        if not text:
            raise KnowledgeError("文档内容不能为空")
        chunks = chunk_text(
            text,
            int(kb.get("chunk_size") or 500),
            int(kb.get("chunk_overlap") or 80),
        )
        if not chunks:
            raise KnowledgeError("文档分块结果为空")
        vectors = await self._embed_chunks(kb, chunks)
        payloads = self._build_chunk_payloads(kb, chunks, vectors)
        document = await self.store.add_knowledge_document(
            kb_id,
            title or filename or "未命名文档",
            filename,
            text,
            payloads,
        )
        return {**document, "chunk_count": len(payloads)}

    async def delete_document(self, kb_id: str, doc_id: str) -> bool:
        return await self.store.delete_knowledge_document(kb_id, doc_id)

    async def reindex_kb(self, kb_id: str) -> dict[str, Any]:
        kb = await self.store.get_knowledge_base(kb_id)
        if kb is None:
            raise KnowledgeError(f"知识库不存在: {kb_id}")
        documents = await self.store.list_knowledge_documents(kb_id)
        total_chunks = 0
        for document in documents:
            chunks = chunk_text(
                str(document.get("content") or ""),
                int(kb.get("chunk_size") or 500),
                int(kb.get("chunk_overlap") or 80),
            )
            vectors = await self._embed_chunks(kb, chunks)
            payloads = self._build_chunk_payloads(kb, chunks, vectors)
            await self.store.replace_document_chunks(kb_id, str(document["id"]), payloads)
            total_chunks += len(payloads)
        return {"documents": len(documents), "chunks": total_chunks}

    async def search_builtin(
        self,
        query: str,
        *,
        kb_ids: list[str] | None = None,
        top_k: int | None = None,
        threshold: float | None = None,
    ) -> list[dict[str, Any]]:
        query = str(query or "").strip()
        if not query:
            return []
        kbs = await self.store.list_knowledge_bases()
        if kb_ids:
            wanted = set(kb_ids)
            kbs = [kb for kb in kbs if str(kb.get("id") or "") in wanted]
        if not kbs:
            return []
        kb_map = {str(kb["id"]): kb for kb in kbs}
        chunks = await self.store.list_knowledge_chunks(kb_ids=list(kb_map))
        if not chunks:
            return []
        cfg = self._cfg()
        default_top_k = int(top_k or cfg.get("top_k") or 5)
        # Embed query once per embedding model used by candidate KBs.
        query_vectors: dict[str, list[float]] = {}
        models = {str(kb.get("embedding_model_id") or "") for kb in kbs}
        for model_id in models:
            try:
                vectors = await self.provider_manager.embed_texts(
                    [query], model_id=model_id or None
                )
                if vectors:
                    query_vectors[model_id] = vectors[0]
            except Exception as exc:  # noqa: BLE001
                logger.debug("Builtin KB embedding query failed (%s): %s", model_id, exc)
        scored: list[dict[str, Any]] = []
        for chunk in chunks:
            kb = kb_map.get(str(chunk.get("kb_id") or ""))
            if kb is None:
                continue
            text = str(chunk.get("content") or "")
            sparse = sparse_score(query, text)
            model_id = str(kb.get("embedding_model_id") or "")
            dense = cosine_score(query_vectors.get(model_id) or [], chunk.get("vector") or [])
            if query_vectors.get(model_id):
                score = round(sparse * 0.4 + dense * 0.6, 4) if sparse > 0 else round(dense, 4)
            else:
                score = sparse
            min_score = (
                float(threshold)
                if threshold is not None
                else float(kb.get("score_threshold") or cfg.get("score_threshold") or 0.0)
            )
            if score <= 0 or score < min_score:
                continue
            title = str(chunk.get("document_title") or chunk.get("document_filename") or "文档")
            line = {
                "source_type": "builtin",
                "provider_id": "",
                "kb_id": str(chunk.get("kb_id") or ""),
                "kb_name": str(kb.get("name") or ""),
                "document_id": str(chunk.get("document_id") or ""),
                "document_title": title,
                "filename": str(chunk.get("document_filename") or ""),
                "chunk_id": str(chunk.get("id") or ""),
                "chunk_index": int(chunk.get("chunk_index") or 0),
                "content": text,
                "score": score,
                "citation": f"{kb.get('name')} / {title}",
            }
            scored.append(line)
        scored.sort(key=lambda item: float(item["score"]), reverse=True)
        return scored[: max(1, min(default_top_k, 20))]

    # ---- external providers --------------------------------------------
    def external_providers(self, enabled_only: bool = True) -> list[dict[str, Any]]:
        providers = self._cfg().get("external_providers") or []
        result: list[dict[str, Any]] = []
        for provider in providers:
            if not isinstance(provider, dict):
                continue
            if enabled_only and not bool(provider.get("enabled", True)):
                continue
            provider_id = str(provider.get("id") or "").strip()
            if not provider_id:
                continue
            item = dict(provider)
            item["id"] = provider_id
            result.append(item)
        return result

    def _external_headers(self, provider: dict[str, Any]) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        custom = provider.get("headers") or {}
        if isinstance(custom, dict):
            headers.update({str(k): str(v) for k, v in custom.items()})
        api_key = str(provider.get("api_key") or "")
        if not api_key:
            return headers
        auth_type = str(provider.get("auth_type") or "auto").strip().lower()
        provider_type = str(provider.get("type") or "").strip().lower()
        if auth_type == "auto":
            auth_type = "x_api_key" if provider_type == "weknora" else "bearer"
        lower_headers = {key.lower() for key in headers}
        if auth_type == "x_api_key" and "x-api-key" not in lower_headers:
            headers["X-API-Key"] = api_key
        elif auth_type == "bearer" and "authorization" not in lower_headers:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    @staticmethod
    def _join_url(api_base: str, path: str) -> str:
        base = str(api_base or "").strip().rstrip("/")
        if not base:
            raise KnowledgeError("外部知识库 api_base 不能为空")
        clean_path = "/" + str(path or "").lstrip("/")
        if base.endswith("/api/v1") and clean_path.startswith("/api/v1/"):
            clean_path = clean_path[len("/api/v1") :]
        return base + clean_path

    async def _external_search_one(
        self,
        provider: dict[str, Any],
        query: str,
        *,
        top_k: int,
        threshold: float | None = None,
    ) -> list[dict[str, Any]]:
        provider_type = str(provider.get("type") or "generic_openapi").strip().lower()
        dataset_id = str(provider.get("dataset_id") or "").strip()
        api_base = str(provider.get("api_base") or "").strip()
        options = provider.get("options") if isinstance(provider.get("options"), dict) else {}
        timeout = aiohttp.ClientTimeout(total=float(provider.get("timeout") or 30))
        headers = self._external_headers(provider)
        headers["Content-Type"] = "application/json"
        resolved_threshold = (
            float(threshold)
            if threshold is not None
            else float(options.get("threshold") or self._cfg().get("score_threshold") or 0.0)
        )
        method = "POST"
        url = ""
        payload: dict[str, Any] = {}
        params: dict[str, Any] | None = None

        if provider_type == "weknora":
            if not dataset_id:
                raise KnowledgeError("WeKnora 需要填写 dataset_id（知识库 ID）")
            url = self._join_url(api_base, f"/api/v1/knowledge-bases/{dataset_id}/hybrid-search")
            payload = {
                "query_text": query,
                "match_count": top_k,
                "vector_threshold": float(options.get("vector_threshold") or 0.0),
                "keyword_threshold": float(options.get("keyword_threshold") or 0.0),
            }
            if options.get("disable_vector_match"):
                payload["disable_vector_match"] = True
            if options.get("disable_keywords_match"):
                payload["disable_keywords_match"] = True
            if options.get("knowledge_ids"):
                payload["knowledge_ids"] = options["knowledge_ids"]
            if isinstance(options.get("rerank"), dict):
                payload["rerank"] = options["rerank"]
        elif provider_type == "dify":
            if not dataset_id:
                raise KnowledgeError("Dify 需要填写 dataset_id")
            url = self._join_url(api_base, f"/datasets/{dataset_id}/retrieve")
            payload = {
                "query": query,
                "retrieval_model": {
                    "search_method": str(options.get("search_method") or "hybrid_search"),
                    "top_k": top_k,
                    "score_threshold_enabled": resolved_threshold > 0,
                    "score_threshold": resolved_threshold,
                    "reranking_enable": bool(options.get("reranking_enable", False)),
                },
            }
        elif provider_type == "ragflow":
            if not dataset_id:
                raise KnowledgeError("RAGFlow 需要填写 dataset_id")
            url = self._join_url(api_base, "/api/v1/retrieval")
            payload = {
                "question": query,
                "dataset_ids": [item.strip() for item in dataset_id.split(",") if item.strip()],
                "top_k": top_k,
                "page_size": top_k,
                "similarity_threshold": resolved_threshold,
            }
        elif provider_type == "anythingllm":
            slug = dataset_id or str(options.get("workspace_slug") or "").strip()
            if not slug:
                raise KnowledgeError("AnythingLLM 需要填写 dataset_id（workspace slug）")
            url = self._join_url(api_base, f"/api/v1/workspace/{slug}/search")
            payload = {
                "query": query,
                "topN": top_k,
                "similarityThreshold": resolved_threshold,
            }
        else:
            path = str(options.get("path") or "/search").format(dataset_id=dataset_id)
            method = str(options.get("method") or "POST").upper()
            url = self._join_url(api_base, path)
            query_field = str(options.get("query_field") or "query")
            top_k_field = str(options.get("top_k_field") or "top_k")
            static_body = (
                options.get("static_body") if isinstance(options.get("static_body"), dict) else {}
            )
            if method == "GET":
                params = {
                    **{str(k): v for k, v in static_body.items()},
                    query_field: query,
                    top_k_field: top_k,
                }
                if options.get("threshold_field"):
                    params[str(options["threshold_field"])] = resolved_threshold
            else:
                payload = {
                    **static_body,
                    query_field: query,
                    top_k_field: top_k,
                }
                if str(options.get("dataset_id_field") or ""):
                    payload[str(options["dataset_id_field"])] = dataset_id
                if options.get("threshold_field"):
                    payload[str(options["threshold_field"])] = resolved_threshold

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.request(
                    method,
                    url,
                    headers=headers,
                    json=payload if method != "GET" else None,
                    params=params,
                ) as response:
                    text = await response.text()
                    if response.status >= 400:
                        raise KnowledgeError(f"外部知识库 HTTP {response.status}: {text[:300]}")
                    data = json.loads(text)
        except KnowledgeError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise KnowledgeError(f"外部知识库请求失败: {exc}") from exc

        provider_name = str(provider.get("name") or provider.get("id") or provider_type)
        hits: list[dict[str, Any]] = []
        if provider_type == "weknora":
            rows = data.get("data") if isinstance(data, dict) else data
            if not isinstance(rows, list):
                rows = []
            for item in rows:
                if not isinstance(item, dict):
                    continue
                content = str(item.get("content") or item.get("matched_content") or "").strip()
                if not content:
                    continue
                title = str(
                    item.get("knowledge_title")
                    or item.get("knowledge_filename")
                    or item.get("knowledge_id")
                    or "WeKnora 文档"
                )
                hits.append(
                    {
                        "source_type": "external",
                        "provider_id": str(provider.get("id") or ""),
                        "provider_name": provider_name,
                        "kb_id": dataset_id,
                        "kb_name": provider_name,
                        "document_id": str(item.get("knowledge_id") or ""),
                        "document_title": title,
                        "filename": str(item.get("knowledge_filename") or ""),
                        "chunk_id": str(item.get("id") or ""),
                        "chunk_index": int(item.get("chunk_index") or item.get("seq") or 0),
                        "content": content,
                        "score": float(item.get("score") or 0.0),
                        "citation": f"{provider_name} / {title}",
                    }
                )
        elif provider_type == "dify":
            for item in (data.get("records") or []) if isinstance(data, dict) else []:
                segment = item.get("segment") or {}
                content = str(segment.get("content") or "").strip()
                if not content:
                    continue
                document = segment.get("document") or {}
                title = str(document.get("name") or item.get("title") or "Dify 文档")
                hits.append(
                    {
                        "source_type": "external",
                        "provider_id": str(provider.get("id") or ""),
                        "provider_name": provider_name,
                        "kb_id": dataset_id,
                        "kb_name": provider_name,
                        "document_id": str(document.get("id") or ""),
                        "document_title": title,
                        "filename": title,
                        "chunk_id": str(segment.get("id") or ""),
                        "chunk_index": int(segment.get("position") or 0),
                        "content": content,
                        "score": float(item.get("score") or 0.0),
                        "citation": f"{provider_name} / {title}",
                    }
                )
        elif provider_type == "ragflow":
            rows = (data.get("data") or {}).get("chunks") if isinstance(data, dict) else []
            for item in rows or []:
                if not isinstance(item, dict):
                    continue
                content = str(item.get("content") or item.get("content_with_weight") or "").strip()
                if not content:
                    continue
                title = str(
                    item.get("document_keyword")
                    or item.get("docnm_kwd")
                    or item.get("document_name")
                    or "RAGFlow 文档"
                )
                hits.append(
                    {
                        "source_type": "external",
                        "provider_id": str(provider.get("id") or ""),
                        "provider_name": provider_name,
                        "kb_id": dataset_id,
                        "kb_name": provider_name,
                        "document_id": str(item.get("document_id") or ""),
                        "document_title": title,
                        "filename": title,
                        "chunk_id": str(item.get("id") or ""),
                        "chunk_index": int(item.get("position") or 0),
                        "content": content,
                        "score": float(item.get("similarity") or item.get("score") or 0.0),
                        "citation": f"{provider_name} / {title}",
                    }
                )
        else:
            results_path = str(options.get("results_path") or "data")
            content_field = str(options.get("content_field") or "content")
            title_field = str(options.get("title_field") or "title")
            score_field = str(options.get("score_field") or "score")
            if provider_type == "anythingllm":
                rows = data.get("results") if isinstance(data, dict) else data
                content_field = str(options.get("content_field") or "text")
                title_field = str(options.get("title_field") or "title")
                score_field = str(options.get("score_field") or "score")
            else:
                rows = _dot_get(data, results_path, [])
            if isinstance(rows, dict):
                rows = (
                    rows.get("results")
                    or rows.get("records")
                    or rows.get("chunks")
                    or rows.get("items")
                    or rows.get("list")
                    or []
                )
            if not isinstance(rows, list):
                rows = []
            for item in rows:
                if not isinstance(item, dict):
                    continue
                content = _dot_get(item, content_field)
                if content is None:
                    content = item.get("content") or item.get("text") or item.get("snippet")
                content = str(content or "").strip()
                if not content:
                    continue
                title = str(
                    _dot_get(item, title_field, "")
                    or item.get("knowledge_title")
                    or item.get("name")
                    or "外部文档"
                )
                score = _dot_get(item, score_field, 0.0)
                try:
                    score_value = float(score or 0.0)
                except (TypeError, ValueError):
                    score_value = 0.0
                item_id = str(
                    item.get("id") or item.get("chunk_id") or item.get("document_id") or ""
                )
                hits.append(
                    {
                        "source_type": "external",
                        "provider_id": str(provider.get("id") or ""),
                        "provider_name": provider_name,
                        "kb_id": dataset_id,
                        "kb_name": provider_name,
                        "document_id": str(
                            item.get("document_id")
                            or item.get("doc_id")
                            or item.get("knowledge_id")
                            or ""
                        ),
                        "document_title": title,
                        "filename": str(
                            item.get("filename") or item.get("knowledge_filename") or ""
                        ),
                        "chunk_id": item_id,
                        "chunk_index": int(item.get("chunk_index") or item.get("position") or 0),
                        "content": content,
                        "score": score_value,
                        "citation": f"{provider_name} / {title}",
                    }
                )
        hits.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
        return hits[: max(1, min(int(top_k), 20))]

    async def search_external(
        self,
        query: str,
        *,
        provider_ids: list[str] | None = None,
        top_k: int | None = None,
        threshold: float | None = None,
    ) -> list[dict[str, Any]]:
        query = str(query or "").strip()
        if not query:
            return []
        providers = self.external_providers(enabled_only=True)
        if provider_ids:
            wanted = set(provider_ids)
            providers = [item for item in providers if item["id"] in wanted]
        if not providers:
            return []
        cfg = self._cfg()
        limit = int(top_k or cfg.get("top_k") or 5)
        results = await asyncio.gather(
            *[
                self._external_search_one(provider, query, top_k=limit, threshold=threshold)
                for provider in providers
            ],
            return_exceptions=True,
        )
        hits: list[dict[str, Any]] = []
        for provider, outcome in zip(providers, results):
            if isinstance(outcome, Exception):
                logger.warning(
                    "External knowledge provider %s failed: %s",
                    provider.get("id"),
                    outcome,
                )
                continue
            hits.extend(outcome)
        hits.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
        return await self._rerank_hits(query, hits, limit)

    async def _rerank_hits(
        self, query: str, hits: list[dict[str, Any]], limit: int
    ) -> list[dict[str, Any]]:
        cfg = self._cfg()
        if not hits or not bool(cfg.get("rerank_enabled", True)):
            return hits[: max(1, min(limit, 20))]
        candidates = list(hits[:24])
        for item in candidates:
            lexical = sparse_score(query, str(item.get("content") or ""))
            base = float(item.get("score") or 0.0)
            item["rerank_score"] = round(base * 0.7 + lexical * 0.3, 4)
        candidates.sort(
            key=lambda item: (float(item.get("rerank_score") or 0), float(item.get("score") or 0)),
            reverse=True,
        )
        model_id = str(cfg.get("rerank_model_id") or "").strip()
        if (
            model_id
            and self.provider_manager is not None
            and hasattr(self.provider_manager, "rerank")
        ):
            try:
                documents = [str(hit.get("content") or "")[:1200] for hit in candidates[:20]]
                ranked_rows = await self.provider_manager.rerank(
                    query,
                    documents,
                    model_id=model_id,
                    top_n=len(documents),
                )
                ranked: list[dict[str, Any]] = []
                seen: set[int] = set()
                for row in ranked_rows:
                    if not isinstance(row, dict) or row.get("index") is None:
                        continue
                    idx = int(row.get("index"))
                    if 0 <= idx < len(candidates) and idx not in seen:
                        seen.add(idx)
                        item = candidates[idx]
                        try:
                            item["rerank_score"] = round(
                                float(row.get("relevance_score") or 0.0), 4
                            )
                        except (TypeError, ValueError):
                            pass
                        ranked.append(item)
                if ranked:
                    ranked.extend(item for idx, item in enumerate(candidates) if idx not in seen)
                    candidates = ranked
            except Exception as exc:  # noqa: BLE001
                logger.debug("Knowledge rerank model failed, using heuristic order: %s", exc)
        # Light source diversity penalty so one document cannot dominate all slots.
        final: list[dict[str, Any]] = []
        seen_docs: Counter[str] = Counter()
        remaining = list(candidates)
        while remaining and len(final) < max(1, min(limit, 20)):
            best_idx = 0
            best_value = -1.0
            for idx, item in enumerate(remaining):
                doc_key = str(item.get("document_id") or item.get("citation") or "")
                score = float(item.get("rerank_score") or item.get("score") or 0.0)
                value = score - 0.08 * seen_docs[doc_key]
                if value > best_value:
                    best_value = value
                    best_idx = idx
            chosen = remaining.pop(best_idx)
            final.append(chosen)
            doc_key = str(chosen.get("document_id") or chosen.get("citation") or "")
            seen_docs[doc_key] += 1
        return final

    async def search_all(
        self,
        query: str,
        *,
        kb_ids: list[str] | None = None,
        provider_ids: list[str] | None = None,
        top_k: int | None = None,
        threshold: float | None = None,
        include_builtin: bool = True,
        include_external: bool = True,
    ) -> list[dict[str, Any]]:
        if not bool(self._cfg().get("enabled", True)):
            return []
        cfg = self._cfg()
        limit = int(top_k or cfg.get("top_k") or 5)
        tasks: list[Any] = []
        candidate_limit = min(20, max(limit * 4, limit))
        if include_builtin:
            tasks.append(
                self.search_builtin(
                    query, kb_ids=kb_ids, top_k=candidate_limit, threshold=threshold
                )
            )
        if include_external:
            tasks.append(
                self.search_external(
                    query,
                    provider_ids=provider_ids,
                    top_k=candidate_limit,
                    threshold=threshold,
                )
            )
        if not tasks:
            return []
        results = await asyncio.gather(*tasks, return_exceptions=True)
        hits: list[dict[str, Any]] = []
        for outcome in results:
            if isinstance(outcome, Exception):
                logger.warning("Knowledge search failed: %s", outcome)
                continue
            hits.extend(outcome)
        hits.sort(key=lambda item: float(item.get("score") or 0.0), reverse=True)
        return hits[: max(1, min(limit, 20))]

    async def test_external_provider(self, provider: dict[str, Any]) -> dict[str, Any]:
        started = time.monotonic()
        query = "ping"
        options = provider.get("options") if isinstance(provider.get("options"), dict) else {}
        if options.get("test_query"):
            query = str(options["test_query"])
        hits = await self._external_search_one(provider, query, top_k=1)
        return {
            "ok": True,
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
            "hits": len(hits),
            "sample": hits[:1],
        }


def format_knowledge_prompt(hits: list[dict[str, Any]], max_chars: int = 4000) -> str:
    if not hits:
        return ""
    header = (
        "以下是知识库检索结果。请优先依据这些内容回答，并在引用时标注来源（格式：[来源: 知识库名 / 文档名]）。"
        "如果检索结果不足以回答，请明确说明，不要编造。"
    )
    lines = [header]
    used = len(header)
    for idx, hit in enumerate(hits, start=1):
        source = str(hit.get("citation") or hit.get("kb_name") or "知识库")
        content = " ".join(str(hit.get("content") or "").split())
        if not content:
            continue
        line = f"[{idx}] [来源: {source}] score={hit.get('score', 0)}\n{content}"
        if used + len(line) + 2 > max_chars:
            remaining = (
                max_chars - used - len(f"[{idx}] [来源: {source}] score={hit.get('score', 0)}\n")
            )
            if remaining > 80:
                lines.append(line[: remaining - 1] + "…")
            break
        lines.append(line)
        used += len(line) + 2
    return "\n\n".join(lines) if len(lines) > 1 else ""
