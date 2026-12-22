"""UniCore business-side helpers. Requires cryptography and httpx, no admin credentials."""
import base64
import hashlib
import hmac
import json
import time

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def bearer(private_key, platform_code, kid, user_id):
    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT", "kid": kid}
    claims = {"iss": platform_code, "sub": user_id, "iat": now, "exp": now + 300}
    data = b".".join(_b64(json.dumps(part, separators=(",", ":")).encode()) for part in (header, claims))
    signature = private_key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    return "Bearer " + (data + b"." + _b64(signature)).decode("ascii")


def verified_event(secret, headers, raw):
    """Pass original bytes and a case-insensitive header mapping. Persist event_id before 2xx."""
    try:
        fields = dict(item.split("=", 1) for item in headers["X-UniCore-Signature"].split(","))
        timestamp = fields["t"]
        if abs(time.time() - int(timestamp)) > 300:
            raise ValueError("stale webhook")
        expected = hmac.new(secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(fields["v1"], expected):
            raise ValueError("invalid signature")
        event = json.loads(raw)
        if not isinstance(event, dict) or event["event_id"] != headers["X-Request-Id"]:
            raise ValueError("invalid event")
        return event
    except (KeyError, TypeError) as exc:
        raise ValueError("invalid webhook") from exc


class Client:
    def __init__(self, http, private_key, platform_code, kid):
        self.http = http  # httpx.Client(base_url="https://host:18445/api/v1/", verify=ssl_context)
        self.key = private_key
        self.code = platform_code
        self.kid = kid

    def request(self, user_id, method, path, *, body=None, key=None):
        """Only pass backend-defined relative API paths. Retry a logical write with the same key."""
        if not path or ":" in path or path.startswith("/") or ".." in path:
            raise ValueError("expected a relative API path")
        headers = {"Authorization": bearer(self.key, self.code, self.kid, user_id)}
        if key:
            headers["Idempotency-Key"] = key
        return self.http.request(method, path, json=body, headers=headers, follow_redirects=False)

