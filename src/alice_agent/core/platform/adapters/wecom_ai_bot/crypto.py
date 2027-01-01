"""WeCom callback message crypto (SHA1 signature + AES-256-CBC JSON payload)."""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import time
from typing import Any

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


class WecomCryptoError(ValueError):
    pass


class WecomCrypto:
    def __init__(self, token: str, encoding_aes_key: str, receive_id: str = "") -> None:
        try:
            self.key = base64.b64decode(encoding_aes_key + "=")
        except Exception as exc:  # noqa: BLE001
            raise WecomCryptoError(f"Invalid EncodingAESKey: {exc}") from exc
        if len(self.key) != 32:
            raise WecomCryptoError("EncodingAESKey must decode to 32 bytes")
        self.token = token
        self.receive_id = receive_id

    def signature(self, timestamp: str, nonce: str, encrypt: str) -> str:
        parts = sorted([str(self.token), str(timestamp), str(nonce), str(encrypt)])
        return hashlib.sha1("".join(parts).encode("utf-8")).hexdigest()

    def verify_signature(
        self, msg_signature: str, timestamp: str, nonce: str, encrypt: str
    ) -> bool:
        return self.signature(timestamp, nonce, encrypt) == msg_signature

    def _cipher(self) -> Cipher:
        return Cipher(algorithms.AES(self.key), modes.CBC(self.key[:16]))

    def encrypt(self, plain: str) -> str:
        raw = plain.encode("utf-8")
        body = (
            b"0123456789abcdef"
            + struct.pack("I", socket.htonl(len(raw)))
            + raw
            + self.receive_id.encode("utf-8")
        )
        pad = 32 - (len(body) % 32)
        body += bytes([pad]) * pad
        encryptor = self._cipher().encryptor()
        ciphertext = encryptor.update(body) + encryptor.finalize()
        return base64.b64encode(ciphertext).decode("utf-8")

    def decrypt(self, encrypt_b64: str) -> str:
        try:
            ciphertext = base64.b64decode(encrypt_b64)
            decryptor = self._cipher().decryptor()
            plain = decryptor.update(ciphertext) + decryptor.finalize()
            pad = plain[-1]
            if pad < 1 or pad > 32:
                raise WecomCryptoError("Invalid padding")
            content = plain[16:-pad]
            json_len = socket.ntohl(struct.unpack("I", content[:4])[0])
            json_text = content[4 : 4 + json_len].decode("utf-8")
            from_receive_id = content[4 + json_len :].decode("utf-8")
        except WecomCryptoError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise WecomCryptoError(f"Decrypt failed: {exc}") from exc
        if self.receive_id and from_receive_id != self.receive_id:
            raise WecomCryptoError("receiveid mismatch")
        return json_text

    def decrypt_http_message(
        self, post_data: bytes, msg_signature: str, timestamp: str, nonce: str
    ) -> dict[str, Any]:
        try:
            payload = json.loads(post_data.decode("utf-8"))
            encrypt = payload["encrypt"]
        except Exception as exc:  # noqa: BLE001
            raise WecomCryptoError(f"Invalid callback body: {exc}") from exc
        if not self.verify_signature(msg_signature, timestamp, nonce, encrypt):
            raise WecomCryptoError("Signature mismatch")
        return json.loads(self.decrypt(encrypt))

    def encrypt_http_message(self, plain: str, nonce: str, timestamp: str | None = None) -> str:
        ts = str(timestamp or int(time.time()))
        encrypt = self.encrypt(plain)
        sig = self.signature(ts, nonce, encrypt)
        return json.dumps(
            {
                "encrypt": encrypt,
                "msgsignature": sig,
                "timestamp": ts,
                "nonce": nonce,
            },
            ensure_ascii=False,
        )

    def verify_url(self, msg_signature: str, timestamp: str, nonce: str, echostr: str) -> str:
        if not self.verify_signature(msg_signature, timestamp, nonce, echostr):
            raise WecomCryptoError("Signature mismatch")
        return self.decrypt(echostr)
