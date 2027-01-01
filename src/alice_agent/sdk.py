"""Synchronous Python SDK for the Alice_Agent dashboard REST and JSON-RPC APIs."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar
from typing import Any


class AliceSDKError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        code: str = "sdk_error",
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details


class AliceClient:
    """Small synchronous client for automation scripts and CLI RPC.

    Args:
        base_url: Dashboard base URL, e.g. ``http://127.0.0.1:6185``.
        username: Admin username (defaults to ``admin``).
        password: Admin password; when provided the client logs in immediately.
        timeout: HTTP request timeout in seconds.
    """

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:6185",
        *,
        username: str | None = None,
        password: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username or os.environ.get("ALICE_AGENT_ADMIN_USERNAME") or "admin"
        self.timeout = timeout
        self.cookie_jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookie_jar)
        )
        initial_password = password or os.environ.get("ALICE_AGENT_ADMIN_PASSWORD")
        if initial_password:
            self.login(initial_password)

    def _send(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                body = {}
            err = body.get("error") if isinstance(body, dict) else None
            if isinstance(err, dict):
                raise AliceSDKError(
                    str(err.get("message") or f"HTTP {exc.code}"),
                    status=exc.code,
                    code=str(err.get("code") or "api_error"),
                    details=err.get("details"),
                ) from exc
            if isinstance(body, dict) and "error" in body and body.get("error"):
                raise AliceSDKError(
                    str(body["error"]),
                    status=exc.code,
                    code="rpc_error",
                    details=body.get("error"),
                ) from exc
            raise AliceSDKError(f"HTTP {exc.code}: {exc.reason}", status=exc.code) from exc
        except urllib.error.URLError as exc:
            raise AliceSDKError(f"Connection failed: {exc.reason}", code="network_error") from exc
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except json.JSONDecodeError as exc:
            raise AliceSDKError("Invalid JSON response", code="invalid_response") from exc

    def api(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        """Call a REST endpoint and return the unwrapped ``data`` payload."""
        if not path.startswith("/api/v1/"):
            path = f"/api/v1{path if path.startswith('/') else '/' + path}"
        body = self._send(method, path, payload)
        if isinstance(body, dict) and body.get("error"):
            err = body["error"]
            raise AliceSDKError(
                str(err.get("message") if isinstance(err, dict) else err),
                code=str(err.get("code") if isinstance(err, dict) else "api_error"),
                details=err.get("details") if isinstance(err, dict) else None,
            )
        if isinstance(body, dict) and "data" in body:
            return body["data"]
        return body

    def login(self, password: str, username: str | None = None) -> dict[str, Any]:
        username = username or self.username
        result = self._send(
            "POST", "/api/v1/auth/login", {"username": username, "password": password}
        )
        if isinstance(result, dict) and result.get("error"):
            err = result["error"]
            raise AliceSDKError(str(err.get("message") or "Login failed"), code="unauthorized")
        return (result.get("data") or {}) if isinstance(result, dict) else {}

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        """Invoke a JSON-RPC 2.0 method and return its result."""
        req_id = uuid.uuid4().hex[:12]
        body = self._send(
            "POST",
            "/api/v1/rpc",
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}},
        )
        if not isinstance(body, dict):
            raise AliceSDKError("Invalid RPC response", code="invalid_response")
        if body.get("error"):
            err = body["error"]
            if isinstance(err, dict):
                raise AliceSDKError(
                    str(err.get("message") or "RPC error"),
                    code=str(err.get("code") or "rpc_error"),
                    details=err,
                )
            raise AliceSDKError(str(err), code="rpc_error")
        return body.get("result")

    # Convenience wrappers
    def health(self) -> Any:
        return self.rpc("health")

    def list_bots(self) -> Any:
        return self.rpc("bots.list")

    def start_bot(self, bot_id: str) -> Any:
        return self.rpc("bots.start", {"bot_id": bot_id})

    def stop_bot(self, bot_id: str) -> Any:
        return self.rpc("bots.stop", {"bot_id": bot_id})

    def list_sessions(self, limit: int = 100) -> Any:
        return self.rpc("sessions.list", {"limit": limit})

    def session_messages(self, session_id: str, limit: int = 200) -> Any:
        return self.rpc("sessions.messages", {"session_id": session_id, "limit": limit})

    def list_traces(self, limit: int = 50) -> Any:
        return self.rpc("traces.list", {"limit": limit})

    def get_trace(self, trace_id: str) -> Any:
        return self.rpc("traces.get", {"trace_id": trace_id})

    def provider_health(self) -> Any:
        return self.rpc("providers.health")

    def list_memories(self, limit: int = 100) -> Any:
        return self.rpc("memories.list", {"limit": limit})

    def list_audit_logs(self, limit: int = 200, action: str = "", q: str = "") -> Any:
        return self.rpc("audit.list", {"limit": limit, "action": action, "q": q})

    def __enter__(self) -> AliceClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.cookie_jar.clear()
