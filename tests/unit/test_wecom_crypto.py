from __future__ import annotations

import base64
import json

import pytest

from alice_agent.core.platform.adapters.wecom_ai_bot.crypto import (
    WecomCrypto,
    WecomCryptoError,
)


def make_crypto() -> WecomCrypto:
    key = base64.b64encode(b"0123456789abcdef0123456789abcdef").decode("utf-8").rstrip("=")
    return WecomCrypto("test-token", key)


def test_signature_verify_and_encrypt_roundtrip() -> None:
    crypto = make_crypto()
    plain = json.dumps({"msgtype": "text", "text": {"content": "你好"}}, ensure_ascii=False)
    encrypt = crypto.encrypt(plain)
    assert crypto.decrypt(encrypt) == plain
    sig = crypto.signature("1700000000", "nonce", encrypt)
    assert crypto.verify_signature(sig, "1700000000", "nonce", encrypt)
    assert not crypto.verify_signature("bad", "1700000000", "nonce", encrypt)

    http_msg = crypto.encrypt_http_message(plain, "nonce", "1700000000")
    payload = json.loads(http_msg)
    assert set(payload) == {"encrypt", "msgsignature", "timestamp", "nonce"}
    decrypted = crypto.decrypt_http_message(
        http_msg.encode("utf-8"), payload["msgsignature"], "1700000000", "nonce"
    )
    assert decrypted["msgtype"] == "text"


def test_verify_url_and_bad_signature() -> None:
    crypto = make_crypto()
    echostr = crypto.encrypt("echo-value")
    sig = crypto.signature("123", "n", echostr)
    assert crypto.verify_url(sig, "123", "n", echostr) == "echo-value"
    with pytest.raises(WecomCryptoError):
        crypto.verify_url("bad", "123", "n", echostr)
    with pytest.raises(WecomCryptoError):
        crypto.decrypt_http_message(b'{"encrypt":"x"}', "bad", "1", "n")
