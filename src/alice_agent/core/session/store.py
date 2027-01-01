"""SQLite session, message, trace and usage store (stdlib sqlite3, thread-offloaded)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    umo TEXT NOT NULL,
    platform TEXT DEFAULT '',
    adapter_id TEXT DEFAULT '',
    title TEXT DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    trace_id TEXT DEFAULT '',
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    content_type TEXT DEFAULT 'text',
    meta TEXT DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
CREATE TABLE IF NOT EXISTS compactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    first_kept_message_id INTEGER DEFAULT 0,
    tokens_before INTEGER DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS trace_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT NOT NULL,
    ts REAL NOT NULL,
    event TEXT NOT NULL,
    data TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_trace_events_trace ON trace_events(trace_id, id);
CREATE TABLE IF NOT EXISTS usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trace_id TEXT DEFAULT '',
    session_id TEXT DEFAULT '',
    umo TEXT DEFAULT '',
    model TEXT DEFAULT '',
    prompt_tokens INTEGER DEFAULT 0,
    completion_tokens INTEGER DEFAULT 0,
    ttft_ms REAL DEFAULT 0,
    duration_ms REAL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS kv_store (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'preference',
    content TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    status TEXT NOT NULL DEFAULT 'active',
    confidence REAL NOT NULL DEFAULT 1.0,
    source_trace_id TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    last_used_at REAL NOT NULL DEFAULT 0,
    use_count INTEGER NOT NULL DEFAULT 0,
    expires_at REAL
);
CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(scope, scope_id, status);
"""

# Numbered schema migrations. Existing databases are backed up before migrating.
SCHEMA_VERSION = 6
MIGRATIONS: list[tuple[int, str, str]] = [
    (
        2,
        "audit_logs",
        """
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '{}',
    ip TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_ts ON audit_logs(ts DESC);
CREATE INDEX IF NOT EXISTS idx_audit_logs_action ON audit_logs(action, ts DESC);
""",
    ),
    (
        3,
        "live_chat_projects_api_keys_cron",
        """
ALTER TABLE sessions ADD COLUMN project_id TEXT NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS chat_projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    workspace_dir TEXT DEFAULT '',
    system_prompt TEXT DEFAULT '',
    model_id TEXT DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    key_prefix TEXT NOT NULL DEFAULT '',
    key_hash TEXT NOT NULL UNIQUE,
    scopes TEXT NOT NULL DEFAULT '["chat"]',
    created_by TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    last_used_at REAL NOT NULL DEFAULT 0,
    revoked_at REAL
);
CREATE TABLE IF NOT EXISTS cron_jobs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    schedule_type TEXT NOT NULL DEFAULT 'cron',
    cron_expr TEXT NOT NULL DEFAULT '',
    interval_seconds INTEGER NOT NULL DEFAULT 0,
    run_at REAL,
    target_umo TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    next_run_at REAL,
    last_run_at REAL,
    last_status TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cron_jobs_next ON cron_jobs(enabled, next_run_at);
CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_id, updated_at DESC);
""",
    ),
    (
        4,
        "self_operation_owners",
        """
ALTER TABLE cron_jobs ADD COLUMN created_by TEXT NOT NULL DEFAULT '';
ALTER TABLE chat_projects ADD COLUMN created_by TEXT NOT NULL DEFAULT '';
""",
    ),
    (
        5,
        "builtin_knowledge_base",
        """
CREATE TABLE IF NOT EXISTS knowledge_bases (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    embedding_model_id TEXT DEFAULT '',
    chunk_size INTEGER NOT NULL DEFAULT 500,
    chunk_overlap INTEGER NOT NULL DEFAULT 80,
    top_k INTEGER NOT NULL DEFAULT 5,
    score_threshold REAL NOT NULL DEFAULT 0.0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_documents (
    id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL,
    title TEXT NOT NULL,
    filename TEXT DEFAULT '',
    content TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_chunks (
    id TEXT PRIMARY KEY,
    kb_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    vector TEXT NOT NULL DEFAULT '[]',
    token_count INTEGER NOT NULL DEFAULT 0,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_knowledge_documents_kb ON knowledge_documents(kb_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_kb ON knowledge_chunks(kb_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_doc ON knowledge_chunks(document_id);
""",
    ),
    (
        6,
        "memory_types_and_scopes",
        """
ALTER TABLE memories ADD COLUMN memory_type TEXT NOT NULL DEFAULT 'long_term';
ALTER TABLE memories ADD COLUMN approval_reason TEXT NOT NULL DEFAULT '';
UPDATE memories SET scope = 'global', scope_id = 'global' WHERE scope IN ('user', 'agent');
CREATE INDEX IF NOT EXISTS idx_memories_type ON memories(memory_type, scope, status);
""",
    ),
]


class SessionStore:
    def __init__(
        self,
        db_path: Path | str,
        *,
        hub: Any = None,
        backup_dir: Path | str | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.hub = hub
        self.backup_dir = Path(backup_dir) if backup_dir else None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()
        self._db_lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self.migrations_applied: list[int] = []
        self.last_migration_backup: str = ""

    async def initialize(self) -> None:
        await asyncio.to_thread(self._init_sync)

    def _init_sync(self) -> None:
        is_existing = self.db_path.exists() and self.db_path.stat().st_size > 0
        current_version = 0
        if is_existing:
            probe = sqlite3.connect(self.db_path)
            try:
                row = probe.execute("PRAGMA user_version").fetchone()
                current_version = int(row[0] if row else 0)
            finally:
                probe.close()
        if is_existing and current_version < SCHEMA_VERSION and self.backup_dir is not None:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            stamped = time.strftime("%Y%m%d_%H%M%S")
            backup_path = self.backup_dir / f"pre_migrate_to_v{SCHEMA_VERSION}_{stamped}.db"
            source = sqlite3.connect(self.db_path)
            target = sqlite3.connect(backup_path)
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()
            self.last_migration_backup = str(backup_path)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.executescript(_SCHEMA)
        version_row = conn.execute("PRAGMA user_version").fetchone()
        version = int(version_row[0] if version_row else 0)
        if version == 0:
            version = 1
            conn.execute(f"PRAGMA user_version = {version}")
        for migration_version, _name, sql in MIGRATIONS:
            if migration_version > version:
                conn.executescript(sql)
                conn.execute(f"PRAGMA user_version = {migration_version}")
                version = migration_version
                self.migrations_applied.append(migration_version)
        conn.commit()
        self._conn = conn

    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with self._db_lock:
            assert self._conn is not None
            self._conn.execute(sql, params)
            self._conn.commit()

    def _fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._db_lock:
            assert self._conn is not None
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def _fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self._fetchall(sql, params)
        return rows[0] if rows else None

    async def backup_to(self, dest_path: Path | str) -> None:
        """Create a consistent SQLite backup even while the service is running."""
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if self._conn is None:
            if self.db_path.is_file():
                dest.write_bytes(self.db_path.read_bytes())
            return
        await asyncio.to_thread(self._backup_sync, dest)

    def _backup_sync(self, dest: Path) -> None:
        with self._db_lock:
            assert self._conn is not None
            target = sqlite3.connect(dest)
            try:
                self._conn.backup(target)
            finally:
                target.close()

    def _close_sync(self, conn: sqlite3.Connection) -> None:
        with self._db_lock:
            conn.close()

    async def close(self) -> None:
        if self._conn is not None:
            conn, self._conn = self._conn, None
            await asyncio.to_thread(self._close_sync, conn)

    # ---- sessions ------------------------------------------------------
    async def get_or_create_session(
        self,
        umo: str,
        *,
        platform: str = "",
        adapter_id: str = "",
        title: str = "",
    ) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(
                self._get_or_create_session_sync, umo, platform, adapter_id, title
            )

    def _get_or_create_session_sync(
        self, umo: str, platform: str, adapter_id: str, title: str
    ) -> dict[str, Any]:
        active = self._fetchone(
            "SELECT value FROM kv_store WHERE key = ?", (f"active_session:{umo}",)
        )
        if active:
            try:
                session_id = json.loads(active["value"])
                existing = self._fetchone("SELECT * FROM sessions WHERE id = ?", (session_id,))
                if existing:
                    return existing
            except Exception:
                pass
        existing = self._fetchone(
            "SELECT * FROM sessions WHERE umo = ? ORDER BY created_at ASC LIMIT 1", (umo,)
        )
        if existing:
            return existing
        now = time.time()
        session_id = f"s_{uuid.uuid4().hex[:16]}"
        self._execute(
            "INSERT INTO sessions (id, umo, platform, adapter_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (session_id, umo, platform, adapter_id, title or umo, now, now),
        )
        return self._fetchone("SELECT * FROM sessions WHERE id = ?", (session_id,)) or {}

    async def list_sessions(self, limit: int = 100) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._fetchall,
            "SELECT * FROM sessions ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        )

    async def search_sessions(self, query: str, limit: int = 100) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._search_sessions_sync, str(query or "").strip(), max(1, min(limit, 500))
        )

    def _search_sessions_sync(self, query: str, limit: int) -> list[dict[str, Any]]:
        if not query:
            return self._fetchall(
                "SELECT * FROM sessions ORDER BY updated_at DESC LIMIT ?", (limit,)
            )
        like = f"%{query}%"
        return self._fetchall(
            "SELECT s.*, "
            "EXISTS(SELECT 1 FROM messages m WHERE m.session_id = s.id "
            "AND (m.content LIKE ? OR m.meta LIKE ?)) AS message_match "
            "FROM sessions s WHERE s.title LIKE ? OR s.umo LIKE ? OR s.id LIKE ? "
            "OR EXISTS(SELECT 1 FROM messages m2 WHERE m2.session_id = s.id "
            "AND (m2.content LIKE ? OR m2.meta LIKE ?)) "
            "ORDER BY s.updated_at DESC LIMIT ?",
            (like, like, like, like, like, like, like, limit),
        )

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(
            self._fetchone, "SELECT * FROM sessions WHERE id = ?", (session_id,)
        )

    async def set_active_session(self, umo: str, session_id: str) -> None:
        await self.set_kv(f"active_session:{umo}", session_id)

    async def get_active_session_id(self, umo: str) -> str:
        value = await self.get_kv(f"active_session:{umo}", "")
        return str(value or "")

    async def list_sessions_for_umo(self, umo: str) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._fetchall,
            "SELECT s.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS message_count "
            "FROM sessions s WHERE s.umo = ? ORDER BY s.created_at ASC",
            (umo,),
        )

    async def create_session_branch(
        self,
        umo: str,
        source_session_id: str,
        *,
        cutoff_id: int | None = None,
        label: str = "",
        copy_messages: bool = True,
    ) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(
                self._create_session_branch_sync,
                umo,
                source_session_id,
                cutoff_id,
                label,
                copy_messages,
            )

    def _create_session_branch_sync(
        self,
        umo: str,
        source_session_id: str,
        cutoff_id: int | None,
        label: str,
        copy_messages: bool,
    ) -> dict[str, Any]:
        source = self._fetchone("SELECT * FROM sessions WHERE id = ?", (source_session_id,))
        if source is None:
            raise KeyError(source_session_id)
        now = time.time()
        new_id = f"s_{uuid.uuid4().hex[:16]}"
        title = str(source.get("title") or umo)
        if label:
            title = f"{title} · {label}"
        self._execute(
            "INSERT INTO sessions (id, umo, platform, adapter_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (new_id, umo, source.get("platform"), source.get("adapter_id"), title, now, now),
        )
        copied = 0
        if copy_messages:
            rows = self._fetchall(
                "SELECT role, content, content_type, meta FROM messages WHERE session_id = ? "
                + ("AND id <= ? " if cutoff_id is not None else "")
                + "ORDER BY id ASC",
                (source_session_id, cutoff_id) if cutoff_id is not None else (source_session_id,),
            )
            for row in rows:
                now2 = time.time()
                self._execute(
                    "INSERT INTO messages (session_id, trace_id, role, content, content_type, meta, created_at) "
                    "VALUES (?, '', ?, ?, ?, ?, ?)",
                    (
                        new_id,
                        row["role"],
                        row["content"],
                        row["content_type"],
                        row["meta"],
                        now2,
                    ),
                )
                copied += 1
        self._execute(
            "INSERT INTO kv_store (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (f"active_session:{umo}", json.dumps(new_id), now),
        )
        result = self._fetchone("SELECT * FROM sessions WHERE id = ?", (new_id,)) or {}
        result["copied_messages"] = copied
        return result

    async def reset_session_context(self, session_id: str) -> int:
        async with self._lock:
            return await asyncio.to_thread(self._reset_session_context_sync, session_id)

    def _reset_session_context_sync(self, session_id: str) -> int:
        row = self._fetchone(
            "SELECT COUNT(*) AS count FROM messages WHERE session_id = ?", (session_id,)
        )
        removed = int((row or {}).get("count") or 0)
        self._execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        self._execute("DELETE FROM compactions WHERE session_id = ?", (session_id,))
        return removed

    async def latest_trace_id(self, session_id: str) -> str:
        row = await asyncio.to_thread(
            self._fetchone,
            "SELECT trace_id FROM messages WHERE session_id = ? AND trace_id != '' "
            "ORDER BY id DESC LIMIT 1",
            (session_id,),
        )
        return str((row or {}).get("trace_id") or "")

    async def delete_session(self, session_id: str) -> None:
        async with self._lock:
            await asyncio.to_thread(self._delete_session_sync, session_id)

    def _delete_session_sync(self, session_id: str) -> None:
        session = self._fetchone("SELECT umo FROM sessions WHERE id = ?", (session_id,))
        umo = str((session or {}).get("umo") or "")
        self._execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        self._execute("DELETE FROM compactions WHERE session_id = ?", (session_id,))
        self._execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        if umo:
            active = self._fetchone(
                "SELECT value FROM kv_store WHERE key = ?", (f"active_session:{umo}",)
            )
            if active:
                try:
                    active_id = json.loads(active["value"])
                except Exception:
                    active_id = None
                if active_id == session_id:
                    remaining = self._fetchone(
                        "SELECT id FROM sessions WHERE umo = ? ORDER BY updated_at DESC LIMIT 1",
                        (umo,),
                    )
                    if remaining:
                        self._execute(
                            "UPDATE kv_store SET value = ?, updated_at = ? WHERE key = ?",
                            (json.dumps(remaining["id"]), time.time(), f"active_session:{umo}"),
                        )
                    else:
                        self._execute(
                            "DELETE FROM kv_store WHERE key = ?", (f"active_session:{umo}",)
                        )

    # ---- messages ------------------------------------------------------
    async def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        trace_id: str = "",
        content_type: str = "text",
        meta: dict[str, Any] | None = None,
    ) -> int:
        async with self._lock:
            message_id = await asyncio.to_thread(
                self._add_message_sync,
                session_id,
                role,
                content,
                trace_id,
                content_type,
                meta or {},
            )
        if self.hub is not None:
            try:
                self.hub.publish(
                    "session_message",
                    {
                        "session_id": session_id,
                        "trace_id": trace_id,
                        "message_id": message_id,
                        "role": role,
                        "content_type": content_type,
                    },
                )
            except Exception:
                pass
        return message_id

    def _add_message_sync(
        self,
        session_id: str,
        role: str,
        content: str,
        trace_id: str,
        content_type: str,
        meta: dict[str, Any],
    ) -> int:
        now = time.time()
        with self._db_lock:
            cur = self._conn.execute(  # type: ignore[union-attr]
                "INSERT INTO messages (session_id, trace_id, role, content, content_type, meta, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    trace_id,
                    role,
                    content,
                    content_type,
                    json.dumps(meta, ensure_ascii=False),
                    now,
                ),
            )
            self._execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
            self._conn.commit()  # type: ignore[union-attr]
            return int(cur.lastrowid or 0)

    async def list_messages(self, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(
            self._fetchall,
            "SELECT * FROM messages WHERE session_id = ? ORDER BY id ASC LIMIT ?",
            (session_id, limit),
        )
        for row in rows:
            try:
                row["meta"] = json.loads(row.get("meta") or "{}")
            except json.JSONDecodeError:
                row["meta"] = {}
        return rows

    async def get_latest_compaction(self, session_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(
            self._fetchone,
            "SELECT * FROM compactions WHERE session_id = ? ORDER BY id DESC LIMIT 1",
            (session_id,),
        )

    async def add_compaction(
        self, session_id: str, summary: str, first_kept_message_id: int, tokens_before: int
    ) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._execute,
                "INSERT INTO compactions (session_id, summary, first_kept_message_id, tokens_before, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, summary, first_kept_message_id, tokens_before, time.time()),
            )

    # ---- traces --------------------------------------------------------
    async def record_trace(
        self, trace_id: str, event: str, data: dict[str, Any] | None = None
    ) -> None:
        await asyncio.to_thread(
            self._execute,
            "INSERT INTO trace_events (trace_id, ts, event, data) VALUES (?, ?, ?, ?)",
            (trace_id, time.time(), event, json.dumps(data or {}, ensure_ascii=False, default=str)),
        )

    async def record_audit(
        self,
        action: str,
        *,
        target: str = "",
        detail: dict[str, Any] | None = None,
        actor: str = "admin",
        ip: str = "",
    ) -> None:
        await asyncio.to_thread(
            self._execute,
            "INSERT INTO audit_logs (ts, actor, action, target, detail, ip) VALUES (?, ?, ?, ?, ?, ?)",
            (
                time.time(),
                actor,
                action,
                target,
                json.dumps(detail or {}, ensure_ascii=False, default=str),
                ip,
            ),
        )

    async def list_audit_logs(
        self,
        limit: int = 200,
        *,
        action: str = "",
        q: str = "",
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if action.strip():
            clauses.append("action LIKE ?")
            params.append(f"%{action.strip()}%")
        if q.strip():
            clauses.append("(action LIKE ? OR target LIKE ? OR actor LIKE ? OR detail LIKE ?)")
            pattern = f"%{q.strip()}%"
            params.extend([pattern, pattern, pattern, pattern])
        where = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        params.append(max(1, min(int(limit), 1000)))
        rows = await asyncio.to_thread(
            self._fetchall,
            f"SELECT * FROM audit_logs {where}ORDER BY ts DESC, id DESC LIMIT ?",
            tuple(params),
        )
        for row in rows:
            try:
                row["detail"] = json.loads(row.get("detail") or "{}")
            except json.JSONDecodeError:
                row["detail"] = {}
        return rows

    async def list_traces(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(
            self._fetchall,
            "SELECT trace_id, MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS events "
            "FROM trace_events GROUP BY trace_id ORDER BY started_at DESC LIMIT ?",
            (limit,),
        )
        return rows

    async def get_trace(self, trace_id: str) -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(
            self._fetchall,
            "SELECT * FROM trace_events WHERE trace_id = ? ORDER BY id ASC",
            (trace_id,),
        )
        for row in rows:
            try:
                row["data"] = json.loads(row.get("data") or "{}")
            except json.JSONDecodeError:
                row["data"] = {}
        return rows

    # ---- kv store ------------------------------------------------------
    async def get_kv(self, key: str, default: Any = None) -> Any:
        row = await asyncio.to_thread(
            self._fetchone, "SELECT value FROM kv_store WHERE key = ?", (key,)
        )
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return default

    async def set_kv(self, key: str, value: Any) -> None:
        async with self._lock:
            await asyncio.to_thread(self._set_kv_sync, key, value)

    def _set_kv_sync(self, key: str, value: Any) -> None:
        self._execute(
            "INSERT INTO kv_store (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, json.dumps(value, ensure_ascii=False), time.time()),
        )

    async def delete_kv(self, key: str) -> None:
        async with self._lock:
            await asyncio.to_thread(self._execute, "DELETE FROM kv_store WHERE key = ?", (key,))

    # ---- memories ------------------------------------------------------
    async def add_memory(
        self,
        scope: str,
        scope_id: str,
        content: str,
        *,
        category: str = "preference",
        source: str = "manual",
        status: str = "active",
        confidence: float = 1.0,
        source_trace_id: str = "",
        expires_at: float | None = None,
        memory_type: str = "long_term",
        approval_reason: str = "",
    ) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(
                self._add_memory_sync,
                scope,
                scope_id,
                content,
                category,
                source,
                status,
                confidence,
                source_trace_id,
                expires_at,
                memory_type,
                approval_reason,
            )

    def _add_memory_sync(
        self,
        scope: str,
        scope_id: str,
        content: str,
        category: str,
        source: str,
        status: str,
        confidence: float,
        source_trace_id: str,
        expires_at: float | None,
        memory_type: str,
        approval_reason: str,
    ) -> dict[str, Any]:
        existing = self._fetchone(
            "SELECT * FROM memories WHERE scope = ? AND scope_id = ? AND content = ? "
            "AND memory_type = ? AND status IN ('active', 'pending') LIMIT 1",
            (scope, scope_id, content, memory_type),
        )
        if existing:
            return existing
        now = time.time()
        with self._db_lock:
            cur = self._conn.execute(  # type: ignore[union-attr]
                "INSERT INTO memories (scope, scope_id, category, content, source, status, "
                "confidence, source_trace_id, created_at, updated_at, expires_at, memory_type, "
                "approval_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    scope,
                    scope_id,
                    category,
                    content,
                    source,
                    status,
                    float(confidence),
                    source_trace_id,
                    now,
                    now,
                    expires_at,
                    memory_type,
                    approval_reason,
                ),
            )
            self._conn.commit()  # type: ignore[union-attr]
            return self._fetchone("SELECT * FROM memories WHERE id = ?", (cur.lastrowid,)) or {}

    async def list_memories(
        self,
        *,
        scope: str | None = None,
        scope_id: str | None = None,
        status: str | None = None,
        memory_type: str | None = None,
        query: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._list_memories_sync,
            scope,
            scope_id,
            status,
            memory_type,
            query,
            max(1, min(limit, 500)),
        )

    def _list_memories_sync(
        self,
        scope: str | None,
        scope_id: str | None,
        status: str | None,
        memory_type: str | None,
        query: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if scope:
            clauses.append("scope = ?")
            params.append(scope)
        if scope_id:
            clauses.append("scope_id = ?")
            params.append(scope_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if memory_type:
            clauses.append("memory_type = ?")
            params.append(memory_type)
        if query:
            clauses.append(
                "(content LIKE ? OR category LIKE ? OR scope_id LIKE ? OR source_trace_id LIKE ?)"
            )
            like = f"%{query}%"
            params.extend([like, like, like, like])
        params.append(limit)
        return self._fetchall(
            "SELECT * FROM memories WHERE "
            + " AND ".join(clauses)
            + " ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, "
            "updated_at DESC, id DESC LIMIT ?",
            tuple(params),
        )

    async def memory_scope_ids(self, scope: str) -> list[str]:
        return await asyncio.to_thread(
            self._fetchall,
            "SELECT DISTINCT scope_id FROM memories WHERE scope = ? ORDER BY updated_at DESC",
            (scope,),
        )

    async def get_memory(self, memory_id: int) -> dict[str, Any] | None:
        return await asyncio.to_thread(
            self._fetchone, "SELECT * FROM memories WHERE id = ?", (memory_id,)
        )

    async def update_memory(self, memory_id: int, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "content",
            "category",
            "status",
            "confidence",
            "scope",
            "scope_id",
            "memory_type",
            "approval_reason",
            "expires_at",
        }
        updates = {
            k: v for k, v in fields.items() if k in allowed and (v is not None or k == "expires_at")
        }
        if not updates:
            return await self.get_memory(memory_id)
        async with self._lock:
            return await asyncio.to_thread(self._update_memory_sync, memory_id, updates)

    def _update_memory_sync(self, memory_id: int, updates: dict[str, Any]) -> dict[str, Any] | None:
        if not self._fetchone("SELECT id FROM memories WHERE id = ?", (memory_id,)):
            return None
        updates["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = ?" for key in updates)
        params = tuple(updates.values()) + (memory_id,)
        self._execute(f"UPDATE memories SET {assignments} WHERE id = ?", params)
        return self._fetchone("SELECT * FROM memories WHERE id = ?", (memory_id,))

    async def delete_memory(self, memory_id: int) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._delete_memory_sync, memory_id)

    def _delete_memory_sync(self, memory_id: int) -> bool:
        existing = self._fetchone("SELECT id FROM memories WHERE id = ?", (memory_id,))
        if not existing:
            return False
        self._execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        return True

    async def active_memories_for(
        self,
        *,
        session_umo: str,
        user_umo: str,
        agent_id: str,
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._active_memories_for_sync, session_umo, user_umo, agent_id, now
        )

    def _active_memories_for_sync(
        self,
        session_umo: str,
        user_umo: str,
        agent_id: str,
        now: float | None,
    ) -> list[dict[str, Any]]:
        now_ts = time.time() if now is None else now
        return self._fetchall(
            "SELECT * FROM memories WHERE status = 'active' "
            "AND (expires_at IS NULL OR expires_at > ?) AND ("
            "(scope = 'session' AND scope_id = ?) OR scope = 'global'"
            ") ORDER BY CASE memory_type WHEN 'long_term' THEN 0 ELSE 1 END, "
            "CASE scope WHEN 'global' THEN 0 ELSE 1 END, "
            "CASE category WHEN 'rule' THEN 0 WHEN 'correction' THEN 1 ELSE 2 END, "
            "confidence DESC, updated_at DESC, id DESC LIMIT 100",
            (now_ts, session_umo),
        )

    async def touch_memories(self, memory_ids: list[int]) -> None:
        if not memory_ids:
            return
        await asyncio.to_thread(self._touch_memories_sync, memory_ids)

    def _touch_memories_sync(self, memory_ids: list[int]) -> None:
        placeholders = ",".join("?" for _ in memory_ids)
        now = time.time()
        self._execute(
            f"UPDATE memories SET last_used_at = ?, use_count = use_count + 1 "
            f"WHERE id IN ({placeholders})",
            (now, *memory_ids),
        )

    # ---- chat projects -------------------------------------------------
    async def create_project(
        self,
        name: str,
        *,
        description: str = "",
        workspace_dir: str = "",
        system_prompt: str = "",
        model_id: str = "",
        created_by: str = "",
    ) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(
                self._create_project_sync,
                name,
                description,
                workspace_dir,
                system_prompt,
                model_id,
                created_by,
            )

    def _create_project_sync(
        self,
        name: str,
        description: str,
        workspace_dir: str,
        system_prompt: str,
        model_id: str,
        created_by: str,
    ) -> dict[str, Any]:
        now = time.time()
        project_id = f"prj_{uuid.uuid4().hex[:12]}"
        self._execute(
            "INSERT INTO chat_projects (id, name, description, workspace_dir, system_prompt, model_id, created_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                project_id,
                name,
                description,
                workspace_dir,
                system_prompt,
                model_id,
                created_by,
                now,
                now,
            ),
        )
        return self._fetchone("SELECT * FROM chat_projects WHERE id = ?", (project_id,)) or {}

    async def list_projects(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._fetchall, "SELECT * FROM chat_projects ORDER BY updated_at DESC, created_at DESC"
        )

    async def get_project(self, project_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(
            self._fetchone, "SELECT * FROM chat_projects WHERE id = ?", (project_id,)
        )

    async def update_project(self, project_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "name",
            "description",
            "workspace_dir",
            "system_prompt",
            "model_id",
            "created_by",
        }
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return await self.get_project(project_id)
        async with self._lock:
            return await asyncio.to_thread(self._update_project_sync, project_id, updates)

    def _update_project_sync(
        self, project_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        if not self._fetchone("SELECT id FROM chat_projects WHERE id = ?", (project_id,)):
            return None
        updates["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = ?" for key in updates)
        self._execute(
            f"UPDATE chat_projects SET {assignments} WHERE id = ?",
            tuple(updates.values()) + (project_id,),
        )
        return self._fetchone("SELECT * FROM chat_projects WHERE id = ?", (project_id,))

    async def delete_project(self, project_id: str) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._delete_project_sync, project_id)

    def _delete_project_sync(self, project_id: str) -> bool:
        if not self._fetchone("SELECT id FROM chat_projects WHERE id = ?", (project_id,)):
            return False
        self._execute("UPDATE sessions SET project_id = '' WHERE project_id = ?", (project_id,))
        self._execute("DELETE FROM chat_projects WHERE id = ?", (project_id,))
        return True

    async def set_session_project(self, session_id: str, project_id: str) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._execute,
                "UPDATE sessions SET project_id = ?, updated_at = ? WHERE id = ?",
                (project_id, time.time(), session_id),
            )

    async def update_session_title(self, session_id: str, title: str) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._execute,
                "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                (title[:200], time.time(), session_id),
            )

    async def list_sessions_for_project(self, project_id: str) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._fetchall,
            "SELECT s.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS message_count "
            "FROM sessions s WHERE s.project_id = ? ORDER BY s.updated_at DESC",
            (project_id,),
        )

    # ---- API keys -------------------------------------------------------
    @staticmethod
    def _public_api_key(row: dict[str, Any]) -> dict[str, Any]:
        public = {k: v for k, v in row.items() if k != "key_hash"}
        try:
            public["scopes"] = json.loads(public.get("scopes") or "[]")
        except json.JSONDecodeError:
            public["scopes"] = []
        return public

    async def create_api_key(
        self,
        name: str,
        key_prefix: str,
        key_hash: str,
        scopes: list[str],
        *,
        created_by: str = "",
    ) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(
                self._create_api_key_sync, name, key_prefix, key_hash, scopes, created_by
            )

    def _create_api_key_sync(
        self, name: str, key_prefix: str, key_hash: str, scopes: list[str], created_by: str
    ) -> dict[str, Any]:
        now = time.time()
        key_id = f"key_{uuid.uuid4().hex[:12]}"
        self._execute(
            "INSERT INTO api_keys (id, name, key_prefix, key_hash, scopes, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                key_id,
                name,
                key_prefix,
                key_hash,
                json.dumps(scopes, ensure_ascii=False),
                created_by,
                now,
            ),
        )
        row = self._fetchone("SELECT * FROM api_keys WHERE id = ?", (key_id,)) or {}
        return self._public_api_key(row)

    async def list_api_keys(self) -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(
            self._fetchall, "SELECT * FROM api_keys ORDER BY created_at DESC"
        )
        return [self._public_api_key(row) for row in rows]

    async def find_api_key_by_hash(self, key_hash: str) -> dict[str, Any] | None:
        row = await asyncio.to_thread(
            self._fetchone, "SELECT * FROM api_keys WHERE key_hash = ?", (key_hash,)
        )
        if row is None:
            return None
        try:
            row["scopes"] = json.loads(row.get("scopes") or "[]")
        except json.JSONDecodeError:
            row["scopes"] = []
        return row

    async def touch_api_key(self, key_id: str) -> None:
        async with self._lock:
            await asyncio.to_thread(
                self._execute,
                "UPDATE api_keys SET last_used_at = ? WHERE id = ?",
                (time.time(), key_id),
            )

    async def revoke_api_key(self, key_id: str) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._revoke_api_key_sync, key_id)

    def _revoke_api_key_sync(self, key_id: str) -> bool:
        if not self._fetchone("SELECT id FROM api_keys WHERE id = ?", (key_id,)):
            return False
        self._execute("UPDATE api_keys SET revoked_at = ? WHERE id = ?", (time.time(), key_id))
        return True

    async def delete_api_key(self, key_id: str) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._delete_api_key_sync, key_id)

    def _delete_api_key_sync(self, key_id: str) -> bool:
        if not self._fetchone("SELECT id FROM api_keys WHERE id = ?", (key_id,)):
            return False
        self._execute("DELETE FROM api_keys WHERE id = ?", (key_id,))
        return True

    # ---- cron jobs ------------------------------------------------------
    @staticmethod
    def _cron_public(row: dict[str, Any]) -> dict[str, Any]:
        public = dict(row)
        public["enabled"] = bool(public.get("enabled"))
        return public

    async def create_cron_job(self, data: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(self._create_cron_job_sync, data)

    def _create_cron_job_sync(self, data: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        job_id = f"cron_{uuid.uuid4().hex[:12]}"
        self._execute(
            "INSERT INTO cron_jobs (id, name, schedule_type, cron_expr, interval_seconds, run_at, "
            "target_umo, prompt, enabled, next_run_at, created_by, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                str(data.get("name") or ""),
                str(data.get("schedule_type") or "cron"),
                str(data.get("cron_expr") or ""),
                int(data.get("interval_seconds") or 0),
                data.get("run_at"),
                str(data.get("target_umo") or ""),
                str(data.get("prompt") or ""),
                1 if data.get("enabled", True) else 0,
                data.get("next_run_at"),
                str(data.get("created_by") or ""),
                now,
                now,
            ),
        )
        return self._fetchone("SELECT * FROM cron_jobs WHERE id = ?", (job_id,)) or {}

    async def list_cron_jobs(self) -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(
            self._fetchall, "SELECT * FROM cron_jobs ORDER BY created_at DESC"
        )
        return [self._cron_public(row) for row in rows]

    async def get_cron_job(self, job_id: str) -> dict[str, Any] | None:
        row = await asyncio.to_thread(
            self._fetchone, "SELECT * FROM cron_jobs WHERE id = ?", (job_id,)
        )
        return self._cron_public(row) if row else None

    async def update_cron_job(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "name",
            "schedule_type",
            "cron_expr",
            "interval_seconds",
            "run_at",
            "target_umo",
            "prompt",
            "enabled",
            "next_run_at",
            "created_by",
            "last_run_at",
            "last_status",
            "last_error",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return await self.get_cron_job(job_id)
        if "enabled" in updates:
            updates["enabled"] = 1 if updates["enabled"] else 0
        async with self._lock:
            return await asyncio.to_thread(self._update_cron_job_sync, job_id, updates)

    def _update_cron_job_sync(self, job_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        if not self._fetchone("SELECT id FROM cron_jobs WHERE id = ?", (job_id,)):
            return None
        updates["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = ?" for key in updates)
        self._execute(
            f"UPDATE cron_jobs SET {assignments} WHERE id = ?",
            tuple(updates.values()) + (job_id,),
        )
        row = self._fetchone("SELECT * FROM cron_jobs WHERE id = ?", (job_id,))
        return self._cron_public(row) if row else None

    async def delete_cron_job(self, job_id: str) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._delete_cron_job_sync, job_id)

    def _delete_cron_job_sync(self, job_id: str) -> bool:
        if not self._fetchone("SELECT id FROM cron_jobs WHERE id = ?", (job_id,)):
            return False
        self._execute("DELETE FROM cron_jobs WHERE id = ?", (job_id,))
        return True

    async def list_due_cron_jobs(self, now: float) -> list[dict[str, Any]]:
        rows = await asyncio.to_thread(
            self._fetchall,
            "SELECT * FROM cron_jobs WHERE enabled = 1 AND next_run_at IS NOT NULL "
            "AND next_run_at <= ? ORDER BY next_run_at ASC",
            (now,),
        )
        return [self._cron_public(row) for row in rows]

    # ---- builtin knowledge bases ---------------------------------------
    async def create_knowledge_base(self, data: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(self._create_kb_sync, data)

    def _create_kb_sync(self, data: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        kb_id = f"kb_{uuid.uuid4().hex[:12]}"
        self._execute(
            "INSERT INTO knowledge_bases (id, name, description, embedding_model_id, chunk_size, chunk_overlap, top_k, score_threshold, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                kb_id,
                str(data.get("name") or ""),
                str(data.get("description") or ""),
                str(data.get("embedding_model_id") or ""),
                int(data.get("chunk_size") or 500),
                int(data.get("chunk_overlap") or 80),
                int(data.get("top_k") or 5),
                float(data.get("score_threshold") or 0.0),
                now,
                now,
            ),
        )
        return self._get_kb_sync(kb_id) or {}

    def _get_kb_sync(self, kb_id: str) -> dict[str, Any] | None:
        row = self._fetchone(
            "SELECT kb.*, "
            "(SELECT COUNT(*) FROM knowledge_documents d WHERE d.kb_id = kb.id) AS document_count, "
            "(SELECT COUNT(*) FROM knowledge_chunks c WHERE c.kb_id = kb.id) AS chunk_count "
            "FROM knowledge_bases kb WHERE kb.id = ?",
            (kb_id,),
        )
        return row

    async def list_knowledge_bases(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._fetchall,
            "SELECT kb.*, "
            "(SELECT COUNT(*) FROM knowledge_documents d WHERE d.kb_id = kb.id) AS document_count, "
            "(SELECT COUNT(*) FROM knowledge_chunks c WHERE c.kb_id = kb.id) AS chunk_count "
            "FROM knowledge_bases kb ORDER BY kb.updated_at DESC, kb.created_at DESC",
        )

    async def get_knowledge_base(self, kb_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._get_kb_sync, kb_id)

    async def update_knowledge_base(self, kb_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {
            "name",
            "description",
            "embedding_model_id",
            "chunk_size",
            "chunk_overlap",
            "top_k",
            "score_threshold",
        }
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return await self.get_knowledge_base(kb_id)
        async with self._lock:
            return await asyncio.to_thread(self._update_kb_sync, kb_id, updates)

    def _update_kb_sync(self, kb_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        if not self._fetchone("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)):
            return None
        if "chunk_size" in updates:
            updates["chunk_size"] = int(updates["chunk_size"])
        if "chunk_overlap" in updates:
            updates["chunk_overlap"] = int(updates["chunk_overlap"])
        if "top_k" in updates:
            updates["top_k"] = int(updates["top_k"])
        if "score_threshold" in updates:
            updates["score_threshold"] = float(updates["score_threshold"])
        updates["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = ?" for key in updates)
        self._execute(
            f"UPDATE knowledge_bases SET {assignments} WHERE id = ?",
            tuple(updates.values()) + (kb_id,),
        )
        return self._get_kb_sync(kb_id)

    async def delete_knowledge_base(self, kb_id: str) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._delete_kb_sync, kb_id)

    def _delete_kb_sync(self, kb_id: str) -> bool:
        if not self._fetchone("SELECT id FROM knowledge_bases WHERE id = ?", (kb_id,)):
            return False
        self._execute("DELETE FROM knowledge_chunks WHERE kb_id = ?", (kb_id,))
        self._execute("DELETE FROM knowledge_documents WHERE kb_id = ?", (kb_id,))
        self._execute("DELETE FROM knowledge_bases WHERE id = ?", (kb_id,))
        return True

    async def add_knowledge_document(
        self,
        kb_id: str,
        title: str,
        filename: str,
        content: str,
        chunks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(
                self._add_knowledge_document_sync, kb_id, title, filename, content, chunks
            )

    def _add_knowledge_document_sync(
        self,
        kb_id: str,
        title: str,
        filename: str,
        content: str,
        chunks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        now = time.time()
        doc_id = f"doc_{uuid.uuid4().hex[:12]}"
        with self._db_lock:
            conn = self._conn
            assert conn is not None
            try:
                conn.execute(
                    "INSERT INTO knowledge_documents (id, kb_id, title, filename, content, size, chunk_count, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        doc_id,
                        kb_id,
                        title,
                        filename,
                        content,
                        len(content.encode("utf-8")),
                        len(chunks),
                        now,
                        now,
                    ),
                )
                for idx, chunk in enumerate(chunks):
                    conn.execute(
                        "INSERT INTO knowledge_chunks (id, kb_id, document_id, chunk_index, content, vector, token_count, metadata, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            f"chunk_{uuid.uuid4().hex[:12]}",
                            kb_id,
                            doc_id,
                            idx,
                            str(chunk.get("content") or ""),
                            json.dumps(chunk.get("vector") or [], ensure_ascii=False),
                            int(chunk.get("token_count") or 0),
                            json.dumps(chunk.get("metadata") or {}, ensure_ascii=False),
                            now,
                        ),
                    )
                conn.execute("UPDATE knowledge_bases SET updated_at = ? WHERE id = ?", (now, kb_id))
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return self._fetchone("SELECT * FROM knowledge_documents WHERE id = ?", (doc_id,)) or {}

    async def list_knowledge_documents(self, kb_id: str) -> list[dict[str, Any]]:
        return await asyncio.to_thread(
            self._fetchall,
            "SELECT * FROM knowledge_documents WHERE kb_id = ? ORDER BY created_at DESC",
            (kb_id,),
        )

    async def get_knowledge_document(self, doc_id: str) -> dict[str, Any] | None:
        return await asyncio.to_thread(
            self._fetchone, "SELECT * FROM knowledge_documents WHERE id = ?", (doc_id,)
        )

    async def delete_knowledge_document(self, kb_id: str, doc_id: str) -> bool:
        async with self._lock:
            return await asyncio.to_thread(self._delete_knowledge_document_sync, kb_id, doc_id)

    def _delete_knowledge_document_sync(self, kb_id: str, doc_id: str) -> bool:
        row = self._fetchone(
            "SELECT id FROM knowledge_documents WHERE id = ? AND kb_id = ?", (doc_id, kb_id)
        )
        if not row:
            return False
        self._execute(
            "DELETE FROM knowledge_chunks WHERE kb_id = ? AND document_id = ?", (kb_id, doc_id)
        )
        self._execute("DELETE FROM knowledge_documents WHERE id = ?", (doc_id,))
        self._execute(
            "UPDATE knowledge_bases SET updated_at = ? WHERE id = ?", (time.time(), kb_id)
        )
        return True

    async def replace_document_chunks(
        self, kb_id: str, doc_id: str, chunks: list[dict[str, Any]]
    ) -> bool:
        async with self._lock:
            return await asyncio.to_thread(
                self._replace_document_chunks_sync, kb_id, doc_id, chunks
            )

    def _replace_document_chunks_sync(
        self, kb_id: str, doc_id: str, chunks: list[dict[str, Any]]
    ) -> bool:
        row = self._fetchone(
            "SELECT id FROM knowledge_documents WHERE id = ? AND kb_id = ?", (doc_id, kb_id)
        )
        if not row:
            return False
        now = time.time()
        with self._db_lock:
            conn = self._conn
            assert conn is not None
            try:
                conn.execute(
                    "DELETE FROM knowledge_chunks WHERE kb_id = ? AND document_id = ?",
                    (kb_id, doc_id),
                )
                for idx, chunk in enumerate(chunks):
                    conn.execute(
                        "INSERT INTO knowledge_chunks (id, kb_id, document_id, chunk_index, content, vector, token_count, metadata, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            f"chunk_{uuid.uuid4().hex[:12]}",
                            kb_id,
                            doc_id,
                            idx,
                            str(chunk.get("content") or ""),
                            json.dumps(chunk.get("vector") or [], ensure_ascii=False),
                            int(chunk.get("token_count") or 0),
                            json.dumps(chunk.get("metadata") or {}, ensure_ascii=False),
                            now,
                        ),
                    )
                conn.execute(
                    "UPDATE knowledge_documents SET chunk_count = ?, updated_at = ? WHERE id = ?",
                    (len(chunks), now, doc_id),
                )
                conn.execute("UPDATE knowledge_bases SET updated_at = ? WHERE id = ?", (now, kb_id))
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return True

    async def list_knowledge_chunks(
        self, kb_ids: list[str] | None = None, document_id: str | None = None
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if kb_ids is not None:
            if not kb_ids:
                return []
            clauses.append(f"c.kb_id IN ({','.join('?' for _ in kb_ids)})")
            params.extend(kb_ids)
        if document_id:
            clauses.append("c.document_id = ?")
            params.append(document_id)
        where = f"WHERE {' AND '.join(clauses)} " if clauses else ""
        rows = await asyncio.to_thread(
            self._fetchall,
            "SELECT c.*, d.title AS document_title, d.filename AS document_filename, "
            "kb.name AS kb_name "
            "FROM knowledge_chunks c "
            "JOIN knowledge_documents d ON d.id = c.document_id "
            "JOIN knowledge_bases kb ON kb.id = c.kb_id "
            f"{where}ORDER BY c.kb_id, c.document_id, c.chunk_index",
            tuple(params),
        )
        for row in rows:
            try:
                row["vector"] = json.loads(row.get("vector") or "[]")
            except json.JSONDecodeError:
                row["vector"] = []
            try:
                row["metadata"] = json.loads(row.get("metadata") or "{}")
            except json.JSONDecodeError:
                row["metadata"] = {}
        return rows

    # ---- usage ---------------------------------------------------------
    async def record_usage(
        self,
        *,
        trace_id: str,
        session_id: str,
        umo: str,
        model: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        ttft_ms: float = 0,
        duration_ms: float = 0,
    ) -> None:
        await asyncio.to_thread(
            self._execute,
            "INSERT INTO usage (trace_id, session_id, umo, model, prompt_tokens, completion_tokens, "
            "ttft_ms, duration_ms, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                trace_id,
                session_id,
                umo,
                model,
                prompt_tokens,
                completion_tokens,
                ttft_ms,
                duration_ms,
                time.time(),
            ),
        )

    async def usage_trends(self, hours: int = 24, buckets: int = 24) -> dict[str, Any]:
        return await asyncio.to_thread(self._usage_trends_sync, hours, buckets)

    def _usage_trends_sync(self, hours: int, buckets: int) -> dict[str, Any]:
        hours = max(1, min(int(hours), 168))
        bucket_count = max(1, min(int(buckets), 96))
        now = time.time()
        since = now - hours * 3600
        bucket_seconds = (hours * 3600) / bucket_count
        points: list[dict[str, Any]] = []
        for idx in range(bucket_count):
            start = since + idx * bucket_seconds
            points.append(
                {
                    "start": start,
                    "end": start + bucket_seconds,
                    "requests": 0,
                    "ttft_ms": 0.0,
                    "duration_ms": 0.0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "errors": 0,
                }
            )
        rows = self._fetchall(
            "SELECT created_at, ttft_ms, duration_ms, prompt_tokens, completion_tokens "
            "FROM usage WHERE created_at >= ? ORDER BY created_at",
            (since,),
        )
        for row in rows:
            idx = int((float(row.get("created_at") or 0) - since) / bucket_seconds)
            idx = max(0, min(bucket_count - 1, idx))
            point = points[idx]
            point["requests"] += 1
            point["ttft_ms"] += float(row.get("ttft_ms") or 0)
            point["duration_ms"] += float(row.get("duration_ms") or 0)
            point["prompt_tokens"] += int(row.get("prompt_tokens") or 0)
            point["completion_tokens"] += int(row.get("completion_tokens") or 0)
        error_rows = self._fetchall(
            "SELECT ts FROM trace_events WHERE ts >= ? AND event IN ('agent_error', 'pipeline_error')",
            (since,),
        )
        for row in error_rows:
            idx = int((float(row.get("ts") or 0) - since) / bucket_seconds)
            idx = max(0, min(bucket_count - 1, idx))
            points[idx]["errors"] += 1
        result_buckets = []
        for point in points:
            requests = point.pop("requests")
            result_buckets.append(
                {
                    **point,
                    "requests": requests,
                    "avg_ttft_ms": round(point["ttft_ms"] / requests, 2) if requests else 0,
                    "avg_duration_ms": round(point["duration_ms"] / requests, 2) if requests else 0,
                }
            )
        return {"hours": hours, "buckets": result_buckets}

    async def reassign_usage_session(self, old_session_id: str, new_session_id: str) -> None:
        if not old_session_id or not new_session_id or old_session_id == new_session_id:
            return
        async with self._lock:
            await asyncio.to_thread(
                self._execute,
                "UPDATE usage SET session_id = ? WHERE session_id = ?",
                (new_session_id, old_session_id),
            )

    async def usage_summary(self) -> dict[str, Any]:
        row = await asyncio.to_thread(
            self._fetchone,
            "SELECT COUNT(*) AS requests, COALESCE(AVG(ttft_ms),0) AS avg_ttft_ms, "
            "COALESCE(AVG(duration_ms),0) AS avg_duration_ms, "
            "COALESCE(SUM(prompt_tokens),0) AS prompt_tokens, "
            "COALESCE(SUM(completion_tokens),0) AS completion_tokens FROM usage",
        )
        return row or {}

    async def usage_details(self, *, hours: int = 24, limit: int = 10) -> dict[str, Any]:
        return await asyncio.to_thread(self._usage_details_sync, hours, limit)

    def _usage_details_sync(self, hours: int, limit: int) -> dict[str, Any]:
        now = time.time()
        since = now - max(1, min(int(hours), 24 * 365)) * 3600
        where = "WHERE u.created_at >= ?"
        params: tuple[Any, ...] = (since,)
        summary = (
            self._fetchone(
                "SELECT COUNT(*) AS requests, COUNT(DISTINCT u.session_id) AS sessions, "
                "COALESCE(SUM(u.prompt_tokens),0) AS prompt_tokens, "
                "COALESCE(SUM(u.completion_tokens),0) AS completion_tokens, "
                "COALESCE(SUM(u.prompt_tokens + u.completion_tokens),0) AS total_tokens, "
                "COALESCE(AVG(u.ttft_ms),0) AS avg_ttft_ms, "
                "COALESCE(AVG(u.duration_ms),0) AS avg_duration_ms "
                f"FROM usage u {where}",
                params,
            )
            or {}
        )
        models = self._fetchall(
            "SELECT COALESCE(NULLIF(u.model,''), 'unknown') AS model, "
            "COUNT(*) AS requests, "
            "COALESCE(SUM(u.prompt_tokens),0) AS prompt_tokens, "
            "COALESCE(SUM(u.completion_tokens),0) AS completion_tokens, "
            "COALESCE(SUM(u.prompt_tokens + u.completion_tokens),0) AS tokens, "
            "COALESCE(AVG(u.ttft_ms),0) AS avg_ttft_ms, "
            "COALESCE(AVG(u.duration_ms),0) AS avg_duration_ms "
            f"FROM usage u {where} GROUP BY model "
            "ORDER BY tokens DESC, requests DESC LIMIT ?",
            params + (max(1, min(int(limit), 50)),),
        )
        sessions = self._fetchall(
            "SELECT u.session_id, "
            "COALESCE(s.title,'') AS title, COALESCE(s.umo,'') AS umo, "
            "COALESCE(s.platform,'') AS platform, COALESCE(s.adapter_id,'') AS adapter_id, "
            "COUNT(*) AS requests, "
            "COALESCE(SUM(u.prompt_tokens),0) AS prompt_tokens, "
            "COALESCE(SUM(u.completion_tokens),0) AS completion_tokens, "
            "COALESCE(SUM(u.prompt_tokens + u.completion_tokens),0) AS total_tokens, "
            "COALESCE(AVG(u.ttft_ms),0) AS avg_ttft_ms, "
            "COALESCE(AVG(u.duration_ms),0) AS avg_duration_ms, "
            "MAX(u.created_at) AS last_used_at "
            "FROM usage u LEFT JOIN sessions s ON s.id = u.session_id "
            f"{where} GROUP BY u.session_id "
            "ORDER BY total_tokens DESC, requests DESC LIMIT ?",
            params + (max(1, min(int(limit), 50)),),
        )
        return {
            "hours": int(hours),
            "since": since,
            "until": now,
            "summary": summary,
            "models": models,
            "sessions": sessions,
        }

    async def overview_metrics(self) -> dict[str, Any]:
        """Aggregate lightweight dashboard counters in a single worker thread."""
        return await asyncio.to_thread(self._overview_metrics_sync)

    def _overview_metrics_sync(self) -> dict[str, Any]:
        now = time.time()
        since = now - 86400
        sessions = (
            self._fetchone(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(CASE WHEN updated_at >= ? THEN 1 ELSE 0 END),0) AS active_24h, "
                "COALESCE(MAX(updated_at),0) AS last_updated_at FROM sessions",
                (since,),
            )
            or {}
        )
        messages = (
            self._fetchone(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END),0) AS last_24h, "
                "COALESCE(SUM(CASE WHEN created_at >= ? AND role='assistant' THEN 1 ELSE 0 END),0) "
                "AS assistant_24h, COALESCE(MAX(created_at),0) AS last_created_at FROM messages",
                (since, since),
            )
            or {}
        )
        errors = (
            self._fetchone(
                "SELECT COUNT(*) AS total FROM trace_events "
                "WHERE ts >= ? AND event IN ('agent_error', 'pipeline_error')",
                (since,),
            )
            or {}
        )
        memories = (
            self._fetchone(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(CASE WHEN status='active' THEN 1 ELSE 0 END),0) AS active, "
                "COALESCE(SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END),0) AS pending "
                "FROM memories"
            )
            or {}
        )
        cron = (
            self._fetchone(
                "SELECT COUNT(*) AS total, "
                "COALESCE(SUM(CASE WHEN enabled=1 THEN 1 ELSE 0 END),0) AS enabled, "
                "MIN(CASE WHEN enabled=1 AND next_run_at IS NOT NULL AND next_run_at > ? "
                "THEN next_run_at END) AS next_run_at FROM cron_jobs",
                (now,),
            )
            or {}
        )
        usage_24h = (
            self._fetchone(
                "SELECT COUNT(*) AS requests, COALESCE(AVG(ttft_ms),0) AS avg_ttft_ms, "
                "COALESCE(AVG(duration_ms),0) AS avg_duration_ms, "
                "COALESCE(SUM(prompt_tokens),0) AS prompt_tokens, "
                "COALESCE(SUM(completion_tokens),0) AS completion_tokens "
                "FROM usage WHERE created_at >= ?",
                (since,),
            )
            or {}
        )
        models = self._fetchall(
            "SELECT COALESCE(NULLIF(model,''), 'unknown') AS model, COUNT(*) AS requests, "
            "COALESCE(SUM(prompt_tokens + completion_tokens),0) AS tokens, "
            "COALESCE(AVG(ttft_ms),0) AS avg_ttft_ms, "
            "COALESCE(AVG(duration_ms),0) AS avg_duration_ms "
            "FROM usage GROUP BY model ORDER BY requests DESC, tokens DESC LIMIT 5"
        )
        recent_sessions = self._fetchall(
            "SELECT s.id, s.umo, s.platform, s.adapter_id, s.title, s.created_at, s.updated_at, "
            "COALESCE(("
            "SELECT m.content FROM messages m WHERE m.session_id = s.id AND m.role = 'user' "
            "ORDER BY m.id DESC LIMIT 1"
            "), '') AS last_user_message "
            "FROM sessions s ORDER BY s.updated_at DESC LIMIT 5"
        )
        return {
            "sessions": sessions,
            "messages": messages,
            "errors_24h": int(errors.get("total") or 0),
            "memories": memories,
            "cron": cron,
            "usage_24h": usage_24h,
            "models": models,
            "recent_sessions": recent_sessions,
            "last_activity_at": float(
                max(
                    float(sessions.get("last_updated_at") or 0),
                    float(messages.get("last_created_at") or 0),
                )
            ),
        }
