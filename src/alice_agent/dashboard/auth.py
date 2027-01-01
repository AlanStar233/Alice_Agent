"""Single-admin password hashing and cookie token auth."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

PBKDF2_ITERATIONS = 200_000
COOKIE_NAME = "alice_session"
TOKEN_TTL_SECONDS = 7 * 24 * 3600


def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations
    )
    return f"pbkdf2_sha256${iterations}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, iterations_str, salt, expected = stored.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt),
            int(iterations_str),
        )
        return hmac.compare_digest(digest.hex(), expected)
    except Exception:
        return False


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


class TokenManager:
    def __init__(self, secret: str) -> None:
        self.secret = secret.encode("utf-8")

    def create(self, subject: str, ttl_seconds: int = TOKEN_TTL_SECONDS) -> str:
        payload = {"sub": subject, "exp": int(time.time()) + ttl_seconds}
        body = _b64_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        signature = hmac.new(self.secret, body.encode("utf-8"), hashlib.sha256).digest()
        return f"{body}.{_b64_encode(signature)}"

    def verify(self, token: str) -> dict[str, Any] | None:
        try:
            body, sig = token.split(".", 1)
            expected = hmac.new(self.secret, body.encode("utf-8"), hashlib.sha256).digest()
            if not hmac.compare_digest(_b64_encode(expected), sig):
                return None
            payload = json.loads(_b64_decode(body).decode("utf-8"))
            if int(payload.get("exp") or 0) < int(time.time()):
                return None
            return payload
        except Exception:
            return None


class AuthManager:
    def __init__(self, config_manager: Any) -> None:
        self.config_manager = config_manager
        secret = str(config_manager.get("server.secret_key", "") or "")
        if not secret:
            secret = secrets.token_urlsafe(32)
            config_manager.config.setdefault("server", {})["secret_key"] = secret
            config_manager.save()
        self.tokens = TokenManager(secret)

    @property
    def username(self) -> str:
        return str(self.config_manager.get("server.admin_username", "admin") or "admin")

    @property
    def initialized(self) -> bool:
        return bool(self.config_manager.server_password_hash())

    def verify_credentials(self, username: str, password: str) -> bool:
        return username == self.username and verify_password(
            password, self.config_manager.server_password_hash()
        )
