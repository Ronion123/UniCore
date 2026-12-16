from __future__ import annotations

import hashlib

from app.runtime_nodes import hash_node_token, new_node_token, verify_node_token


def test_hash_node_token_is_sha256_hex():
    token = "abc"
    assert hash_node_token(token) == hashlib.sha256(b"abc").hexdigest()


def test_verify_node_token_accepts_matching_token():
    token = new_node_token()
    assert verify_node_token(token, hash_node_token(token)) is True


def test_verify_node_token_rejects_other_token():
    token = new_node_token()
    assert verify_node_token("wrong", hash_node_token(token)) is False


def test_new_node_token_is_unique_and_urlsafe():
    first = new_node_token()
    second = new_node_token()
    assert first != second
    assert len(first) >= 32
    assert " " not in first
