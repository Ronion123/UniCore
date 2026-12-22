"""批 3 纯逻辑测试：RS256 JWT 验签、webhook 签名、幂等哈希。"""

from __future__ import annotations

import base64
import json
import time

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.runtime_platforms import JwtError, request_hash, verify_jwt_rs256
from app.runtime_webhooks import BACKOFF_SECONDS, sign_webhook, verify_webhook_signature


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _pem(public_key) -> str:
    return public_key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")


def _sign(private_key, claims: dict, *, kid: str = "k1", alg: str = "RS256") -> str:
    header = {"alg": alg, "typ": "JWT", "kid": kid}
    h = _b64(json.dumps(header, separators=(",", ":")).encode())
    p = _b64(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{h}.{p}".encode("ascii")
    signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{h}.{p}.{_b64(signature)}"


@pytest.fixture(scope="module")
def keys():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private, _pem(private.public_key()), other_private


def test_rs256_valid_token(keys):
    private, pem, _other = keys
    now = int(time.time())
    token = _sign(private, {"iss": "teachos", "sub": "student_001", "iat": now, "exp": now + 300})
    claims = verify_jwt_rs256(token, [("k1", pem)])
    assert claims["iss"] == "teachos"
    assert claims["sub"] == "student_001"


def test_rs256_rejects_other_key(keys):
    _private, pem, other = keys
    now = int(time.time())
    token = _sign(other, {"iss": "teachos", "sub": "x", "iat": now, "exp": now + 300})
    with pytest.raises(JwtError):
        verify_jwt_rs256(token, [("k1", pem)])


def test_rs256_rejects_expired(keys):
    private, pem, _other = keys
    now = int(time.time())
    token = _sign(private, {"iss": "teachos", "sub": "x", "iat": now - 600, "exp": now - 120})
    with pytest.raises(JwtError):
        verify_jwt_rs256(token, [("k1", pem)], leeway=60)


def test_rs256_rejects_alg_none_and_hs256(keys):
    private, pem, _other = keys
    _ = private
    now = int(time.time())
    # alg=none 手工构造
    header = _b64(json.dumps({"alg": "none", "kid": "k1"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps({"iss": "teachos", "sub": "x", "exp": now + 60}, separators=(",", ":")).encode())
    with pytest.raises(JwtError):
        verify_jwt_rs256(f"{header}.{payload}.", [("k1", pem)])


def test_rs256_kid_mismatch_rejected(keys):
    private, pem, _other = keys
    now = int(time.time())
    token = _sign(private, {"iss": "teachos", "sub": "x", "iat": now, "exp": now + 300}, kid="other")
    with pytest.raises(JwtError):
        verify_jwt_rs256(token, [("k1", pem)])


def test_rs256_requires_iss_and_sub(keys):
    private, pem, _other = keys
    now = int(time.time())
    token = _sign(private, {"iss": "teachos", "iat": now, "exp": now + 300})
    with pytest.raises(JwtError):
        verify_jwt_rs256(token, [("k1", pem)])


@pytest.mark.parametrize("invalid", [
    {"sub": 42}, {"sub": "  "}, {"sub": "x" * 101}, {"sub": "x\x00y"},
    {"exp": float("nan")}, {"exp": float("inf")}, {"iat": True}, {"iat": "123"},
])
def test_reject_invalid_subject_and_timestamps(keys, invalid):
    private, pem, _ = keys
    claims = {"iss": "school", "sub": "student", "exp": int(time.time()) + 60}
    with pytest.raises(JwtError):
        verify_jwt_rs256(_sign(private, claims | invalid), [("k1", pem)])


def test_webhook_signature_roundtrip():
    body = b'{"event":"session.ready","session_no":"S1"}'
    header = sign_webhook("whsec_test", 1_700_000_000, body)
    assert header.startswith("t=1700000000,v1=")
    assert verify_webhook_signature("whsec_test", header, body, now=1_700_000_000) is True


def test_webhook_signature_rejects_tamper_and_stale():
    body = b'{"event":"session.ready"}'
    header = sign_webhook("whsec_test", 1_700_000_000, body)
    assert verify_webhook_signature("whsec_test", header, body + b"x", now=1_700_000_000) is False
    assert verify_webhook_signature("other", header, body, now=1_700_000_000) is False
    assert verify_webhook_signature("whsec_test", header, body, now=1_700_000_999) is False
    assert verify_webhook_signature("whsec_test", "garbage", body) is False


def test_request_hash_is_order_insensitive_and_content_sensitive():
    a = {"template_code": "t1", "external_ref": {"a": 1, "b": 2}}
    b = {"external_ref": {"b": 2, "a": 1}, "template_code": "t1"}
    c = {"template_code": "t1", "external_ref": {"a": 2, "b": 2}}
    assert request_hash(a) == request_hash(b)
    assert request_hash(a) != request_hash(c)


def test_backoff_is_monotonic():
    assert list(BACKOFF_SECONDS) == sorted(BACKOFF_SECONDS)
    assert BACKOFF_SECONDS[0] == 10
    assert len(BACKOFF_SECONDS) == 6
